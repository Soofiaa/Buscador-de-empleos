"""Busca ofertas, las clasifica según tu perfil y las guarda en SQLite. Se ven en la página (servidor.py).

Uso:
    python buscar.py                  # busca y clasifica (también se puede lanzar desde el botón de la página)
    python buscar.py --reclasificar   # re-aplica config.py a lo ya guardado (sin buscar)
"""
import argparse
import csv
import io
import json
import logging
import os
import random
import re
import sqlite3
import sys
import threading
import time
import uuid
from collections import Counter
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import pandas as pd

import bne
import chiletrabajos
import chumi
import config
import laborum
import getonboard
import himalayas
import jobicy
import remotefirstjobs
import exclusiones
import filtros
import puestos
import telemetria
import trabajando
import arbeitnow
import jooble
import weworkremotely
from red import Bloqueo, ClienteHTTP, ErrorFuente, NoEncontrada, USER_AGENT_HTTP
from robots import GestorRobots
from filtros import (ORDEN_MODALIDAD, ORDEN_PRIORIDAD, ZONA, ahora_chile, antiguedad, base_oferta, ciudad_de,
                     clasificar, clave_oferta, normalizar, numero, plural, sin_genero, texto)

VERSION_DB = 9
salida = print   # salida por defecto (consola)
# el servidor pone aquí, en el hilo de cada búsqueda, a quién avisar: así «Buscar» y «Explorar» no se mezclan
salida_del_hilo = threading.local()
# el servidor pone aquí el id de la búsqueda «Buscar empleos» que corre en ese hilo: la normal y la de remotos lo comparten
grupo_del_hilo = threading.local()


def _say(mensaje: str):
    getattr(salida_del_hilo, "fn", salida)(mensaje)


PORTALES = {"bne": bne, "trabajando": trabajando, "chiletrabajos": chiletrabajos, "chumi": chumi, "laborum": laborum}
# APIs que no buscan por texto: una sola solicitud por corrida, sin ubicación (ver getonboard.py, himalayas.py, jobicy.py)
APIS_REMOTAS = {"getonboard": getonboard, "himalayas": himalayas, "jobicy": jobicy, "remotefirstjobs": remotefirstjobs,
                "jooble": jooble, "weworkremotely": weworkremotely, "arbeitnow": arbeitnow}
ESTADOS = ["nueva", "revisada", "postulada", "entrevista", "rechazada", "descartada"]
ESTADOS_CERRADOS = {"postulada", "entrevista", "rechazada", "descartada"}
LIMITE_DESCARTADAS = 300   # la página muestra las descartadas más recientes (con su motivo)
CAMPOS_CLASIF = ["categoria", "razon", "tipo", "prioridad", "modalidad",
                 "contrato", "sueldo", "experiencia", "motivo"]

# ------------------------------------------------------------------ base de datos
def _migrar_v2(con) -> int:
    """v2 -> v3: agrega 'fuente' y recalcula la clave (ahora solo cuenta la ciudad)
    para detectar duplicados entre fuentes. Conserva los estados que ya marcaste."""
    con.execute("ALTER TABLE ofertas ADD COLUMN fuente TEXT DEFAULT 'indeed'")
    filas = con.execute("SELECT url, titulo, empresa, ubicacion FROM ofertas "
                        "ORDER BY (estado = 'nueva'), detectada_en, rowid").fetchall()
    con.execute("UPDATE ofertas SET clave = NULL")
    vistas = set()
    for r in filas:
        k = clave_oferta(r["titulo"], r["empresa"], r["ubicacion"])
        if k in vistas:
            con.execute("DELETE FROM ofertas WHERE url = ?", (r["url"],))
        else:
            vistas.add(k)
            con.execute("UPDATE ofertas SET clave = ? WHERE url = ?", (k, r["url"]))
    return len(filas) - len(vistas)


def _migrar_v3(con) -> None:
    """v3 -> v4: guarda por separado título+empresa y ciudad, para detectar duplicados
    aunque una fuente (Glassdoor) entregue solo 'Chile' como ubicación."""
    con.execute("ALTER TABLE ofertas ADD COLUMN clave_base TEXT")
    con.execute("ALTER TABLE ofertas ADD COLUMN ciudad TEXT DEFAULT ''")
    for r in con.execute("SELECT url, titulo, empresa, ubicacion FROM ofertas").fetchall():
        con.execute("UPDATE ofertas SET clave_base = ?, ciudad = ? WHERE url = ?",
                    (base_oferta(r["titulo"], r["empresa"]), ciudad_de(r["ubicacion"]), r["url"]))


def _migrar_v4(con) -> int:
    """v4 -> v5: la empresa se compara sin sufijos ('Empresas X - Chile' = 'X'). Recalcula las
    claves y une las que ahora coinciden, conservando la que tenga estado de seguimiento."""
    vistas, nuevas, borrar = {}, [], []
    filas = con.execute("SELECT url, titulo, empresa, ubicacion FROM ofertas "
                        "ORDER BY (estado != 'nueva') DESC, detectada_en").fetchall()
    con_ciudad = {base_oferta(r["titulo"], r["empresa"]) for r in filas if ciudad_de(r["ubicacion"])}
    for r in filas:
        clave = clave_oferta(r["titulo"], r["empresa"], r["ubicacion"])
        sin_ciudad_repetida = not ciudad_de(r["ubicacion"]) and base_oferta(r["titulo"], r["empresa"]) in con_ciudad
        if clave in vistas or sin_ciudad_repetida:   # 'Chile' a secas ya existe con ciudad en otra fuente
            borrar.append(r["url"])
            continue
        vistas[clave] = r["url"]
        nuevas.append((clave, base_oferta(r["titulo"], r["empresa"]), ciudad_de(r["ubicacion"]), r["url"]))
    for url in borrar:
        con.execute("DELETE FROM ofertas WHERE url = ?", (url,))
    con.execute("UPDATE ofertas SET clave = 'tmp:' || url")   # evita choques con claves antiguas (UNIQUE)
    con.executemany("UPDATE ofertas SET clave = ?, clave_base = ?, ciudad = ? WHERE url = ?", nuevas)
    return len(borrar)


# las escribe la usuaria, no la búsqueda: reclasificar() y guardar() nunca las tocan
COLUMNAS_SEGUIMIENTO = ["notas", "fecha_postulacion", "fase", "sueldo_manual", "prioridad_manual"]
FASES = ["", "postulacion", "rrhh", "tecnica", "final", "oferta"]      # "" = sin fase
PRIORIDADES = ["Alta", "Media", "Baja"]
BUSY_TIMEOUT_MS = 15_000         # cuánto espera una escritura a que otra termine antes de rendirse ("base ocupada")
AJUSTES_POR_DEFECTO = {          # se insertan solo si faltan; la Automatización (fase D) los usará
    "programacion": {"activa": False, "horas": ["09:00"], "ultimas": {}},
    "fuentes_activas": {s: True for s in config.SITIOS},
    "alertas": {"notificar_navegador": False, "sueldo_minimo": None},
    "soporte": {"incluir": True},   # mostrar la categoría Soporte TI en Ofertas (si no, va a "Fuera de perfil")
    "autocierre": {"ultimo_dia": ""},  # última vez (AAAA-MM-DD) que se cerraron postulaciones de +30 días
}


def leer_ajuste(con, clave: str) -> dict:
    """El ajuste guardado, completado con los valores por defecto (una base v7 anterior puede no tenerlo)."""
    fila = con.execute("SELECT valor FROM ajustes WHERE clave = ?", (clave,)).fetchone()
    guardado = json.loads(fila[0]) if fila else {}
    return {**AJUSTES_POR_DEFECTO.get(clave, {}), **(guardado if isinstance(guardado, dict) else {})}


def guardar_soporte(con, datos) -> dict:
    """POST /api/ajustes/soporte: solo {"incluir": true|false}."""
    if not isinstance(datos, dict) or set(datos) != {"incluir"} or not isinstance(datos["incluir"], bool):
        raise ErrorDatos(400, 'se espera {"incluir": true} o {"incluir": false}')
    with transaccion(con):
        con.execute("INSERT OR REPLACE INTO ajustes (clave, valor) VALUES ('soporte', ?)", (json.dumps({"incluir": datos["incluir"]}),))
    return {"incluir": datos["incluir"]}


def exclusiones_por_defecto() -> dict:
    """Las listas de config.py, en la forma que usa la página."""
    return {"empresas": list(config.EXCLUIR_EMPRESAS),
            "titulo": list(config.EXCLUIR_PRACTICA_TITULO),
            "descripcion": list(config.EXCLUIR_PRACTICA_DESC)}


def leer_exclusiones(con):
    """Exclusiones guardadas (clave 'exclusiones') o None si no hay ninguna válida: en ese caso rige config."""
    fila = con.execute("SELECT valor FROM ajustes WHERE clave = 'exclusiones'").fetchone()
    if not fila:
        return None
    try:
        limpias, errores = exclusiones.validar(json.loads(fila[0]))
    except (ValueError, TypeError):
        return None
    return None if errores else limpias


def aplicar_exclusiones(con) -> None:
    """Carga las exclusiones guardadas en el clasificador. Llamar antes de clasificar."""
    filtros.fijar_exclusiones(leer_exclusiones(con))


def guardar_exclusiones(con, datos) -> dict:
    """POST /api/ajustes/exclusiones: {empresas, titulo, descripcion}. Si algo no pasa la validación, no se guarda."""
    limpias, errores = exclusiones.validar(datos)
    if errores:
        raise ErrorDatos(400, "; ".join(errores))
    with transaccion(con):
        con.execute("INSERT OR REPLACE INTO ajustes (clave, valor) VALUES ('exclusiones', ?)",
                    (json.dumps(limpias, ensure_ascii=False),))
    aplicar_exclusiones(con)
    return limpias


def terminos_puestos_default() -> list[str]:
    """Lo que busca Indeed si Sofia nunca editó la lista: los términos de config (TI + puente)."""
    return list(config.TERMINOS_A) + list(config.TERMINOS_B)


# Listas de términos editables desde Ajustes: clave en la tabla `ajustes` -> valor por defecto (de config). La lista
# de Indeed es 'puestos'; las demás siguen el mismo mecanismo. config.py solo guarda los valores por defecto.
LISTAS_TERMINOS = {
    "puestos": terminos_puestos_default,
    "puestos_linkedin": lambda: list(config.TERMINOS_LINKEDIN),
    "puestos_glassdoor": lambda: list(config.TERMINOS_GLASSDOOR),
    "puestos_secundarios": lambda: list(config.TERMINOS_SECUNDARIOS),
}


def leer_terminos(con, clave: str) -> list[str]:
    """La lista guardada en ajustes con esa clave, o la de config si no hay ninguna o si lo guardado ya no pasa la
    validación (así una búsqueda nunca queda sin términos por un dato roto)."""
    defecto = LISTAS_TERMINOS[clave]
    fila = con.execute("SELECT valor FROM ajustes WHERE clave = ?", (clave,)).fetchone()
    if fila:
        try:
            lista, errores = puestos.validar(json.loads(fila[0]).get("lista"))
        except (ValueError, AttributeError):
            lista, errores = [], ["dato no legible"]
        if lista and not errores:
            return lista
    return defecto()


def guardar_terminos(con, clave: str, datos) -> dict:
    """POST /api/ajustes/<clave>: solo {"lista": [...]}. Si algún término no pasa la validación, no se guarda nada."""
    if clave not in LISTAS_TERMINOS:
        raise ErrorDatos(404, "lista de términos desconocida")
    if not isinstance(datos, dict) or set(datos) != {"lista"}:
        raise ErrorDatos(400, 'se espera {"lista": [...]}')
    lista, errores = puestos.validar(datos["lista"])
    if errores:
        raise ErrorDatos(400, "; ".join(errores))
    with transaccion(con):
        con.execute("INSERT OR REPLACE INTO ajustes (clave, valor) VALUES (?, ?)",
                    (clave, json.dumps({"lista": lista}, ensure_ascii=False)))
    return {"lista": lista}


def leer_puestos(con) -> list[str]:
    """Puestos que busca Indeed (clave 'puestos')."""
    return leer_terminos(con, "puestos")


def guardar_puestos(con, datos) -> dict:
    """POST /api/ajustes/puestos."""
    return guardar_terminos(con, "puestos", datos)


def leer_puestos_linkedin(con) -> list[str]:
    """Puestos que busca LinkedIn (clave 'puestos_linkedin')."""
    return leer_terminos(con, "puestos_linkedin")


def guardar_puestos_linkedin(con, datos) -> dict:
    """POST /api/ajustes/puestos_linkedin."""
    return guardar_terminos(con, "puestos_linkedin", datos)


def leer_puestos_glassdoor(con) -> list[str]:
    """Puestos que busca Glassdoor (clave 'puestos_glassdoor')."""
    return leer_terminos(con, "puestos_glassdoor")


def guardar_puestos_glassdoor(con, datos) -> dict:
    """POST /api/ajustes/puestos_glassdoor."""
    return guardar_terminos(con, "puestos_glassdoor", datos)


def leer_puestos_secundarios(con) -> list[str]:
    """Puestos secundarios (Get on Board, etc.)."""
    return leer_terminos(con, "puestos_secundarios")


def guardar_puestos_secundarios(con, datos) -> dict:
    """POST /api/ajustes/puestos_secundarios."""
    return guardar_terminos(con, "puestos_secundarios", datos)


def leer_ubicaciones(con) -> dict:
    """Ubicaciones guardadas, o fallback a config (UBICACIONES + INCLUIR_REMOTO).
    Retorna: {"lista": [...], "remoto": bool}"""
    fila = con.execute("SELECT valor FROM ajustes WHERE clave = 'ubicaciones'").fetchone()
    if fila:
        try:
            datos = json.loads(fila[0])
            lista = datos.get("lista", [])
            remoto = datos.get("remoto", False)
            if lista or remoto:
                return {"lista": lista, "remoto": remoto}
        except (ValueError, AttributeError):
            pass
    return {"lista": list(config.UBICACIONES), "remoto": config.INCLUIR_REMOTO}


def guardar_ubicaciones(con, datos) -> dict:
    """POST /api/ajustes/ubicaciones: {"lista": [...], "remoto": bool}."""
    if not isinstance(datos, dict):
        raise ErrorDatos(400, 'se espera {"lista": [...], "remoto": true|false}')
    lista = [str(u).strip() for u in datos.get("lista", []) if str(u).strip()]
    if len(lista) > 10 or any(len(u) > 60 or not u.isprintable() for u in lista):
        raise ErrorDatos(400, "hasta 10 ubicaciones, de máximo 60 caracteres cada una")
    remoto = bool(datos.get("remoto", False))
    if not lista and not remoto:
        raise ErrorDatos(400, "necesitas al menos una ubicación o habilitar 'remoto'")
    with transaccion(con):
        con.execute("INSERT OR REPLACE INTO ajustes (clave, valor) VALUES ('ubicaciones', ?)",
                    (json.dumps({"lista": lista, "remoto": remoto}, ensure_ascii=False),))
    return {"lista": lista, "remoto": remoto}


class BaseOcupada(Exception):
    """Otra escritura tuvo la base tomada más de BUSY_TIMEOUT_MS: no se escribió nada."""


def es_base_ocupada(ex: Exception) -> bool:
    return isinstance(ex, sqlite3.OperationalError) and ("locked" in str(ex) or "busy" in str(ex))


def _abrir(path) -> sqlite3.Connection:
    con = sqlite3.connect(path, timeout=BUSY_TIMEOUT_MS / 1000)
    con.row_factory = sqlite3.Row
    con.execute(f"PRAGMA busy_timeout = {int(BUSY_TIMEOUT_MS)}")
    con.execute("PRAGMA journal_mode = WAL")       # la página lee mientras una búsqueda escribe
    return con


class transaccion:
    """BEGIN IMMEDIATE o SAVEPOINT si ya hay una transacción abierta.
    Garantiza atomicidad y permite anidar llamadas sin romper el aislamiento exterior."""
    def __init__(self, con):
        self.con = con
        self.savepoint_name = None

    def __enter__(self):
        if self.con.in_transaction:
            self.savepoint_name = f"sp_{uuid.uuid4().hex[:8]}"
            self.con.execute(f"SAVEPOINT {self.savepoint_name}")
        else:
            try:
                self.con.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as ex:
                if es_base_ocupada(ex):
                    raise BaseOcupada(str(ex)) from ex
                raise
        return self.con

    def __exit__(self, tipo, ex, tb):
        if self.savepoint_name:
            if tipo is None:
                self.con.execute(f"RELEASE {self.savepoint_name}")
            else:
                self.con.execute(f"ROLLBACK TO {self.savepoint_name}")
                self.con.execute(f"RELEASE {self.savepoint_name}")
        else:
            self.con.execute("COMMIT" if tipo is None else "ROLLBACK")
        if ex is not None and es_base_ocupada(ex):
            raise BaseOcupada(str(ex)) from ex
        return False


def _migrar_v7(con) -> None:
    """-> v7, en UNA transacción (si algo falla, la base queda como estaba): columnas de seguimiento (incluida
    prioridad_manual), corridas.origen y las tablas ajustes, alertas y pruebas_fuentes. Idempotente."""
    with transaccion(con):
        existentes = {r[1] for r in con.execute("PRAGMA table_info(ofertas)")}
        for col in COLUMNAS_SEGUIMIENTO:          # una base de la app Node ya trae notas, fecha_postulacion y fase
            if col not in existentes:
                con.execute(f"ALTER TABLE ofertas ADD COLUMN {col} TEXT DEFAULT ''")
        if "origen" not in {r[1] for r in con.execute("PRAGMA table_info(corridas)")}:
            con.execute("ALTER TABLE corridas ADD COLUMN origen TEXT DEFAULT 'manual'")
        con.execute("CREATE TABLE IF NOT EXISTS ajustes (clave TEXT PRIMARY KEY, valor TEXT NOT NULL)")
        con.executemany("INSERT OR IGNORE INTO ajustes (clave, valor) VALUES (?, ?)",
                        [(k, json.dumps(v)) for k, v in AJUSTES_POR_DEFECTO.items()])
        con.execute("""CREATE TABLE IF NOT EXISTS alertas (url TEXT PRIMARY KEY REFERENCES ofertas(url),
                       corrida_id INTEGER, creada_en TEXT, leida INTEGER NOT NULL DEFAULT 0)""")
        con.execute("""CREATE TABLE IF NOT EXISTS pruebas_fuentes (fuente TEXT PRIMARY KEY, probada_en TEXT,
                       ok INTEGER, ms INTEGER, resultados INTEGER, detalle TEXT)""")
        malas = con.execute(f"SELECT COUNT(*) FROM ofertas WHERE COALESCE(fase, '') NOT IN "
                            f"({', '.join('?' * len(FASES))})", FASES).fetchone()[0]
        if malas:
            raise ValueError(f"{plural(malas, 'oferta tiene', 'ofertas tienen')} una fase no válida: "
                             "no se migró nada (la base quedó como estaba)")
        con.execute("PRAGMA user_version = 7")       # v7 exacta: el paso v8 (corridas.grupo) corre después, por su cuenta


# ------------------------------------------------------------------ historial de estados (Fase C)
# Tabla ADITIVA: la base sigue en v7, así que el código anterior la abre igual y solo la ignora (volver atrás = cambiar
# la imagen). Es solo de agregado y lo garantiza la base: triggers que abortan UPDATE y DELETE del historial, y que
# impiden cambiar la url o borrar una oferta que tenga historial (sus filas quedarían huérfanas).
ORIGENES_HISTORIAL = ("tablero", "modal", "lista", "manual", "deshacer", "automatico")
ORIGENES_DE_LA_PAGINA = ("tablero", "lista", "modal")      # 'manual' y 'deshacer' los fija SIEMPRE el servidor
CAMPOS_HISTORIAL = ("estado", "fase", "fecha_postulacion")  # solo _cambiar_seguimiento() los escribe
DDL_HISTORIAL = {                # nombre -> sentencia, en orden (la tabla antes que su índice y sus triggers)
    "historial_estados": """CREATE TABLE IF NOT EXISTS historial_estados (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        url           TEXT NOT NULL,
        estado_antes  TEXT NOT NULL,
        fase_antes    TEXT NOT NULL,
        fecha_antes   TEXT NOT NULL,
        estado_nuevo  TEXT NOT NULL,
        fase_nueva    TEXT NOT NULL,
        fecha_nueva   TEXT NOT NULL,
        cambiado_en   TEXT NOT NULL,
        origen        TEXT NOT NULL CHECK (origen IN ('tablero', 'modal', 'lista', 'manual', 'deshacer', 'automatico')))""",
    "historial_por_oferta": "CREATE INDEX IF NOT EXISTS historial_por_oferta ON historial_estados (url, id)",
    "historial_sin_update": """CREATE TRIGGER IF NOT EXISTS historial_sin_update BEFORE UPDATE ON historial_estados
        BEGIN SELECT RAISE(ABORT, 'historial_estados: solo se agregan filas'); END""",
    "historial_sin_delete": """CREATE TRIGGER IF NOT EXISTS historial_sin_delete BEFORE DELETE ON historial_estados
        BEGIN SELECT RAISE(ABORT, 'historial_estados: solo se agregan filas'); END""",
    "ofertas_url_fija_con_historial": """CREATE TRIGGER IF NOT EXISTS ofertas_url_fija_con_historial
        BEFORE UPDATE OF url ON ofertas WHEN EXISTS (SELECT 1 FROM historial_estados WHERE url = OLD.url)
        BEGIN SELECT RAISE(ABORT, 'la oferta tiene historial: su url no cambia'); END""",
    "ofertas_sin_borrar_con_historial": """CREATE TRIGGER IF NOT EXISTS ofertas_sin_borrar_con_historial
        BEFORE DELETE ON ofertas WHEN EXISTS (SELECT 1 FROM historial_estados WHERE url = OLD.url)
        BEGIN SELECT RAISE(ABORT, 'la oferta tiene historial: no se borra'); END""",
}


def _asegurar_historial(con) -> list[str]:
    """En CADA conexión: comprueba que existan los 6 objetos del historial y recrea los que falten (p. ej. una migración
    futura que reconstruya 'ofertas' se lleva sus triggers). Si están todos, solo lee: no toma el turno de escritura."""
    marcas = ", ".join("?" * len(DDL_HISTORIAL))
    existentes = {r[0] for r in con.execute(f"SELECT name FROM sqlite_master WHERE name IN ({marcas})", list(DDL_HISTORIAL))}
    faltan = [n for n in DDL_HISTORIAL if n not in existentes]
    if faltan:
        with transaccion(con):
            for nombre in faltan:
                con.execute(DDL_HISTORIAL[nombre])
    return faltan


def ahora_utc() -> str:
    """Instante del historial: UTC con desfase explícito ('2026-10-14T00:17:05+00:00'); el cambio de horario no lo afecta."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _cambiar_seguimiento(con, url: str, antes, nuevo: dict, origen: str) -> bool:
    """La ÚNICA función que escribe estado, fase y fecha_postulacion (lo comprueba tests/test_fase_c1.py escaneando el
    código). Va DENTRO de la transacción de quien llama: el cambio y su fila de historial se guardan juntos o ninguno.
    antes = los valores leídos en esa transacción, o None en un alta (queda con antes vacíos). Si nada cambia, no
    escribe nada y devuelve False."""
    if not con.in_transaction:
        raise RuntimeError("_cambiar_seguimiento debe ir dentro de una transacción")
    if origen not in ORIGENES_HISTORIAL:
        raise ValueError(f"origen no válido: {origen!r}")
    if antes is not None and all(antes[c] == nuevo[c] for c in CAMPOS_HISTORIAL):
        return False
    previo = antes or {c: "" for c in CAMPOS_HISTORIAL}
    con.execute("UPDATE ofertas SET estado = ?, fase = ?, fecha_postulacion = ? WHERE url = ?",
                (nuevo["estado"], nuevo["fase"], nuevo["fecha_postulacion"], url))
    con.execute("INSERT INTO historial_estados (url, estado_antes, fase_antes, fecha_antes, estado_nuevo, fase_nueva, "
                "fecha_nueva, cambiado_en, origen) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (url, previo["estado"], previo["fase"], previo["fecha_postulacion"],
                 nuevo["estado"], nuevo["fase"], nuevo["fecha_postulacion"], ahora_utc(), origen))
    return True


def _revierte(deshacer: dict, cambio: dict) -> bool:
    return all(deshacer[a] == cambio[n] and deshacer[n] == cambio[a]
               for a, n in (("estado_antes", "estado_nuevo"), ("fase_antes", "fase_nueva"), ("fecha_antes", "fecha_nueva")))


def en_fase_desde(filas: list[dict], estado: str, fase: str):
    """Desde cuándo (cambiado_en, UTC) la oferta está en su estado y fase actuales, según su historial (por id), o None.
    - Un 'deshacer' que revierte exactamente el cambio vigente anterior anula a ambos: el contador vuelve a su valor.
    - Las filas donde solo cambió la fecha no reinician el contador.
    - Si el último cambio de estado/fase no deja la oferta como está ahora, hubo un hueco (un cambio hecho con el código
      anterior, que no registra): None, y la página usa los días desde la postulación."""
    vigentes = []
    for f in sorted(filas, key=lambda f: f["id"]):
        if f["origen"] == "deshacer" and vigentes and _revierte(f, vigentes[-1]):
            vigentes.pop()
            continue
        vigentes.append(f)
    for f in reversed(vigentes):
        if (f["estado_antes"], f["fase_antes"]) != (f["estado_nuevo"], f["fase_nueva"]):
            return f["cambiado_en"] if (f["estado_nuevo"], f["fase_nueva"]) == (estado, fase or "") else None
    return None


def _migrar_v8(con) -> None:
    """v7 -> v8: corridas.grupo pasa a tener versión propia. Solo agrega la columna si falta: en una base que ya la trae
    (la de hoy) no hace nada, así que es seguro correrla sobre cualquier base v7."""
    if "grupo" not in {r[1] for r in con.execute("PRAGMA table_info(corridas)")}:
        con.execute("ALTER TABLE corridas ADD COLUMN grupo TEXT")       # las filas viejas quedan sin grupo: se agrupan por tiempo
    con.execute("PRAGMA user_version = 8")


def _migrar_v9(con) -> None:
    """v8 -> v9: el CHECK de historial_estados.origen acepta 'automatico'. SQLite no cambia un CHECK con ALTER, así que
    se reconstruye la tabla copiando TODAS las filas tal cual (mismos id). DROP TABLE no dispara los triggers de DELETE.
    Índice y triggers se quitan antes y los recrea _asegurar_historial() al final de conectar()."""
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name = 'historial_estados'").fetchone():
        con.execute(f"PRAGMA user_version = {VERSION_DB}")      # base sin historial: _asegurar_historial la crea ya nueva
        return
    for nombre in DDL_HISTORIAL:
        if nombre.startswith(("historial_sin", "ofertas_")):
            con.execute(f"DROP TRIGGER IF EXISTS {nombre}")
    con.execute("DROP INDEX IF EXISTS historial_por_oferta")
    antes = con.execute("SELECT COUNT(*) FROM historial_estados").fetchone()[0]
    con.execute("""CREATE TABLE historial_v9 (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        url           TEXT NOT NULL,
        estado_antes  TEXT NOT NULL,
        fase_antes    TEXT NOT NULL,
        fecha_antes   TEXT NOT NULL,
        estado_nuevo  TEXT NOT NULL,
        fase_nueva    TEXT NOT NULL,
        fecha_nueva   TEXT NOT NULL,
        cambiado_en   TEXT NOT NULL,
        origen        TEXT NOT NULL CHECK (origen IN ('tablero', 'modal', 'lista', 'manual', 'deshacer', 'automatico')))""")
    columnas = "id, url, estado_antes, fase_antes, fecha_antes, estado_nuevo, fase_nueva, fecha_nueva, cambiado_en, origen"
    con.execute(f"INSERT INTO historial_v9 ({columnas}) SELECT {columnas} FROM historial_estados ORDER BY id")
    con.execute("DROP TABLE historial_estados")
    con.execute("ALTER TABLE historial_v9 RENAME TO historial_estados")
    despues = con.execute("SELECT COUNT(*) FROM historial_estados").fetchone()[0]
    if despues != antes:
        raise ValueError(f"historial_estados: {antes} filas antes y {despues} después; no se migró nada")
    con.execute(f"PRAGMA user_version = {VERSION_DB}")


def _migrar_antiguas(con, version: int) -> int:
    """v2/v3/v4 -> v5, en el orden en que llegaron. NO comitea: lo hace la transacción de quien llama."""
    repetidas = 0
    if version == 2:
        repetidas += _migrar_v2(con)
    if version <= 2 or version == 3:
        _migrar_v3(con)
    repetidas += _migrar_v4(con)
    return repetidas


class BaseMasNueva(RuntimeError):
    """La base tiene una versión MAYOR que la que entiende este código (p. ej. una imagen anterior abriendo una base
    ya migrada): no se toca el archivo, la app se detiene."""


def conectar(path=None) -> sqlite3.Connection:
    """Abre la base y la lleva a la versión actual. Si la versión es MAYOR que VERSION_DB, se detiene con BaseMasNueva
    sin tocar el archivo. Si es v1 (version 0 con tabla ofertas) o 1, la respalda y reinicia. El esquema base se crea si
    falta (idempotente), y cada salto de versión va en UNA transacción (BEGIN IMMEDIATE): si algo falla a mitad de
    camino, la base queda exactamente como estaba."""
    path = path or config.DB_PATH
    if os.path.exists(path):                  # antes de _abrir: su PRAGMA journal_mode = WAL ya escribe en el archivo
        previa = sqlite3.connect(path)
        try:
            version = previa.execute("PRAGMA user_version").fetchone()[0]
        finally:
            previa.close()
        if version > VERSION_DB:
            raise BaseMasNueva(
                f"La base {path} está en la versión {version} y este código solo entiende hasta la {VERSION_DB}. "
                "No se tocó nada. Usa la versión del código que corresponde a esta base, o restaura la referencia "
                "de base de antes de la migración (ver REVERSION_FASE_A.md).")
    con = _abrir(path)
    existe = con.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='ofertas'").fetchone()
    version = con.execute("PRAGMA user_version").fetchone()[0]

    # Respaldo inmediato si la tabla ofertas existe pero la versión es v1 (0) o 1 (las mayores ya se rechazaron arriba)
    if existe and version not in (2, 3, 4, 5, 6, 7, 8, VERSION_DB):
        con.close()
        base, ext = os.path.splitext(path)
        respaldo = f"{base}_antigua_{datetime.now():%Y%m%d%H%M%S}{ext}"
        os.replace(path, respaldo)
        print(f"Base de datos anterior respaldada como {respaldo}")
        con = _abrir(path)
        version = con.execute("PRAGMA user_version").fetchone()[0]

    # 1. Esquema base (crea tablas si faltan, idempotente)
    faltan = [t for t in ("ofertas", "corridas", "terminos_no_disponibles") if not con.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone()]
    if faltan:
        with transaccion(con):
            con.execute("""
                CREATE TABLE IF NOT EXISTS ofertas (
                    url TEXT PRIMARY KEY, clave TEXT UNIQUE,
                    titulo TEXT, empresa TEXT, ubicacion TEXT, publicada TEXT, raw TEXT,
                    categoria TEXT, razon TEXT, tipo TEXT, prioridad TEXT, modalidad TEXT,
                    contrato TEXT, sueldo TEXT, experiencia TEXT, motivo TEXT,
                    estado TEXT DEFAULT 'nueva', busqueda TEXT, detectada_en TEXT,
                    fuente TEXT DEFAULT 'indeed', clave_base TEXT, ciudad TEXT DEFAULT '')""")
            con.execute("""CREATE TABLE IF NOT EXISTS corridas (
                id INTEGER PRIMARY KEY AUTOINCREMENT, inicio TEXT, fin TEXT, nuevas INTEGER, detalle TEXT)""")
            con.execute("""CREATE TABLE IF NOT EXISTS terminos_no_disponibles (
                sitio TEXT, termino TEXT, hasta TEXT, PRIMARY KEY (sitio, termino))""")

    # 2. Migraciones (bloque transaccional)
    if version < VERSION_DB:
        with transaccion(con):
            # v2 -> v5
            if version in (2, 3, 4):
                repetidas = _migrar_antiguas(con, version)
                con.execute("PRAGMA user_version = 5")
                version = 5
                if repetidas:
                    print(f"Base de datos actualizada: {plural(repetidas, 'duplicada', 'duplicadas')} entre fuentes eliminadas")

            # v5/v6 -> v7
            if version < 7:
                _migrar_v7(con)
                version = 7

            # v7 -> v8
            if version < 8:
                _migrar_v8(con)
                version = 8

            # v8 -> v9
            if version < 9:
                _migrar_v9(con)
                version = 9

    _asegurar_historial(con)
    return con


DIAS_AUTOCIERRE = 30


def cerrar_vencidas(con) -> int:
    """Pasa a 'rechazada' («No seleccionada») las postuladas que llevan DIAS_AUTOCIERRE días o más en ese estado (según
    el historial; sin historial, desde fecha_postulacion). Corre una vez por día de Chile: si ya corrió hoy, solo lee.
    Devuelve cuántas cerró. Fase y fecha no cambian; queda en el historial con origen 'automatico'."""
    hoy = ahora_chile().date()
    if leer_ajuste(con, "autocierre").get("ultimo_dia") == hoy.isoformat():
        return 0                                # ya corrió hoy: no toma el turno de escritura
    cerradas = 0
    with transaccion(con):                      # leer y escribir juntos: nada cambia entre medias
        postuladas = con.execute("SELECT url, estado, fase, fecha_postulacion FROM ofertas "
                                 "WHERE estado = 'postulada'").fetchall()
        historial = {}
        for r in con.execute("SELECT h.* FROM historial_estados h JOIN ofertas o ON o.url = h.url "
                             "WHERE o.estado = 'postulada' ORDER BY h.id"):
            historial.setdefault(r["url"], []).append(dict(r))
        for p in postuladas:
            desde_iso = en_fase_desde(historial.get(p["url"], []), p["estado"], p["fase"] or "")
            if desde_iso:
                desde = datetime.fromisoformat(desde_iso).astimezone(ZONA).date()
            else:                               # sin historial (ofertas de antes de la Fase C): la fecha de postulación
                try:
                    desde = datetime.strptime(p["fecha_postulacion"], "%Y-%m-%d").date()
                except (ValueError, TypeError):
                    continue                    # sin fecha no se sabe la antigüedad: no se cierra

            if (hoy - desde).days >= DIAS_AUTOCIERRE:
                anterior = {"estado": p["estado"], "fase": p["fase"] or "", "fecha_postulacion": p["fecha_postulacion"] or ""}
                actual = {**anterior, "estado": "rechazada"}
                if _cambiar_seguimiento(con, p["url"], anterior, actual, "automatico"):
                    cerradas += 1
        con.execute("INSERT OR REPLACE INTO ajustes (clave, valor) VALUES ('autocierre', ?)",
                    (json.dumps({"ultimo_dia": hoy.isoformat()}),))
    return cerradas


def _url_duplicada(con, f: dict):
    """La URL de la oferta que ya tenemos con el mismo título+empresa (aunque venga de otra fuente o con otra URL),
    o None. Misma ciudad, o una de las dos sin ciudad (Glassdoor entrega solo 'Chile')."""
    if f["ciudad"]:
        fila = con.execute("SELECT url FROM ofertas WHERE clave_base = ? AND (ciudad = ? OR ciudad = '' "
                           "OR ciudad IS NULL)", (f["clave_base"], f["ciudad"])).fetchone()
    else:
        fila = con.execute("SELECT url FROM ofertas WHERE clave_base = ?", (f["clave_base"],)).fetchone()
    return fila[0] if fila else None


def _duplicada(con, f: dict) -> bool:
    return _url_duplicada(con, f) is not None


def guardar(con, filas: list[dict]) -> int:
    """Inserta ofertas nuevas. Devuelve cuántas fueron nuevas y relevantes (no descartadas).
    Aplica el tope de ofertas por corrida (config.MAX_OFERTAS_POR_CORRIDA)."""
    if not filas:
        return 0
    # B2: si hay tope, verificamos cuántas se guardaron ya en esta corrida (misma 'detectada_en')
    detectada_en = filas[0]["detectada_en"]
    if config.MAX_OFERTAS_POR_CORRIDA > 0:
        ya_guardadas = con.execute("SELECT COUNT(*) FROM ofertas WHERE detectada_en = ?", (detectada_en,)).fetchone()[0]
        if ya_guardadas >= config.MAX_OFERTAS_POR_CORRIDA:
            return 0
        tope = config.MAX_OFERTAS_POR_CORRIDA - ya_guardadas
        if len(filas) > tope:
            filas = filas[:tope]
            print(f"[buscar] Aviso: se alcanzó el tope de {config.MAX_OFERTAS_POR_CORRIDA} ofertas por corrida; las demás quedan para la próxima búsqueda.")

    nuevas = 0
    for f in filas:
        if _duplicada(con, f):
            continue
        cur = con.execute(
            """INSERT OR IGNORE INTO ofertas
               (url, clave, clave_base, ciudad, titulo, empresa, ubicacion, publicada, raw,
                categoria, razon, tipo, prioridad, modalidad, contrato, sueldo, experiencia,
                motivo, busqueda, detectada_en, fuente)
               VALUES (:url, :clave, :clave_base, :ciudad, :titulo, :empresa, :ubicacion,
                :publicada, :raw, :categoria, :razon, :tipo, :prioridad, :modalidad, :contrato,
                :sueldo, :experiencia, :motivo, :busqueda, :detectada_en, :fuente)""", f)
        if cur.rowcount and f["categoria"] != "descartada":
            nuevas += 1
    con.commit()
    return nuevas


def reclasificar(con) -> Counter:
    """Re-aplica la configuración actual a todo lo guardado (conserva el estado). Las ofertas ingresadas a mano no
    se tocan: su clasificación la decidiste tú."""
    aplicar_exclusiones(con)
    for fila in con.execute("SELECT url, raw FROM ofertas WHERE COALESCE(fuente, '') != 'manual'").fetchall():
        cl = clasificar(json.loads(fila["raw"]))
        con.execute(
            "UPDATE ofertas SET " + ", ".join(f"{c} = :{c}" for c in CAMPOS_CLASIF)
            + " WHERE url = :url", {**cl, "url": fila["url"]})
    con.commit()
    return Counter(r[0] for r in con.execute("SELECT categoria FROM ofertas"))


def _afectada_por_soporte_o_sap(fila) -> bool:
    """La regla (no una lista de URLs) de las ofertas que tocan las reglas de soporte y de SAP / ERP."""
    return fila["razon"] == "soporte / helpdesk" or re.search(r"\bsap\b", normalizar(fila["titulo"] or "")) is not None


def _afectada_por_genero_o_automatizacion(fila) -> bool:
    """Commit (c): títulos con formas de género ("ingeniero/a", "supervisor(a)") o con "automatización"."""
    t = normalizar(fila["titulo"] or "")
    return sin_genero(t) != t or "automatizacion" in t


SELECCIONES_DIRIGIDAS = {"soporte-sap": _afectada_por_soporte_o_sap, "genero-automatizacion": _afectada_por_genero_o_automatizacion}


def reclasificar_dirigida(con, escribir: bool = True, seleccion=_afectada_por_soporte_o_sap) -> list[dict]:
    """Re-aplica la clasificación SOLO a las ofertas de la selección, y solo escribe las que cambian. A diferencia de
    reclasificar(), no toca el resto (aunque el código actual las clasificara distinto). Nunca toca el estado ni las
    columnas de seguimiento. Devuelve los cambios [{url, titulo, antes, despues}]; con escribir=False solo simula."""
    aplicar_exclusiones(con)
    def calcular():
        cambios = []
        for fila in con.execute("SELECT * FROM ofertas").fetchall():
            if fila["fuente"] == "manual" or not seleccion(fila):     # lo ingresado a mano no se reclasifica
                continue
            nueva = clasificar(json.loads(fila["raw"]))
            antes = {c: fila[c] for c in CAMPOS_CLASIF}
            despues = {c: nueva[c] for c in CAMPOS_CLASIF}
            if antes != despues:
                cambios.append({"url": fila["url"], "titulo": fila["titulo"], "antes": antes, "despues": despues})
                if escribir:
                    con.execute("UPDATE ofertas SET " + ", ".join(f"{c} = ?" for c in CAMPOS_CLASIF) + " WHERE url = ?",
                                [despues[c] for c in CAMPOS_CLASIF] + [fila["url"]])
        return cambios
    if not escribir:
        return calcular()
    with transaccion(con):              # todo o nada
        return calcular()


# ------------------------------------------------------------------ scraping
def a_raw(r, fuente="indeed") -> dict:
    """Extrae de una fila de JobSpy solo lo que necesita el clasificador."""
    remoto = r.get("is_remote")
    return {
        "job_url": texto(r.get("job_url")), "title": texto(r.get("title")),
        "company": texto(r.get("company")), "location": texto(r.get("location")),
        "description": texto(r.get("description")), "date_posted": texto(r.get("date_posted")),
        "is_remote": False if remoto is None or pd.isna(remoto) else bool(remoto),
        "min_amount": numero(r.get("min_amount")), "max_amount": numero(r.get("max_amount")),
        "currency": texto(r.get("currency")), "interval": texto(r.get("interval")),
        "fuente": fuente, **({"posted_at": texto(r.get("posted_at"))} if texto(r.get("posted_at")) else {}),
    }


def ventanas_efectivas(con, ahora: datetime, explorar: bool = False) -> dict:
    """Días de antigüedad por fuente: el configurado, o más si pasaron días sin buscar (días desde el fin de la última
    búsqueda + 1, en fechas de Chile), con tope DIAS_MAXIMOS. Sin búsquedas previas, el configurado.
    Con explorar=True solo cuentan las exploraciones anteriores, y la primera mira DIAS_MAXIMOS."""
    hueco = config.DIAS_MAXIMOS if explorar else 0
    # Cada botón lleva su propio hueco: explorar no busca en todas las fuentes, así que no cierra el de la búsqueda
    fila = con.execute("SELECT fin FROM corridas WHERE (COALESCE(origen, '') = 'explorar') = ? "
                       "ORDER BY id DESC LIMIT 1", (explorar,)).fetchone()
    if fila and fila["fin"]:
        try:
            fin = datetime.strptime(fila["fin"][:10], "%Y-%m-%d").date()
            hueco = (ahora.astimezone(ZONA).date() - fin).days + 1
        except ValueError:
            pass
    # LinkedIn no amplía su ventana: si pasan días sin buscar, no trae el hueco entero (lo trae el 961 de 2-11)
    return {s: (config.MAX_ANTIGUEDAD_DIAS.get(s, 1) if s in config.SIN_AMPLIAR_VENTANA
                else min(config.DIAS_MAXIMOS, max(config.MAX_ANTIGUEDAD_DIAS.get(s, 1), hueco)))
            for s in config.SITIOS}


def recientes(df: pd.DataFrame, fuente: str, ahora: datetime, dias: int) -> tuple[pd.DataFrame, int]:
    """Separa por antigüedad antes de clasificar: devuelve (las recientes y las sin fecha, cuántas antiguas se omiten)."""
    if df.empty:
        return df, 0
    viva = [antiguedad(a_raw(r, fuente), ahora, dias) != "antigua" for r in df.to_dict("records")]
    return df[viva], viva.count(False)


def procesar(df: pd.DataFrame, busqueda: str, fuente: str = "indeed") -> list[dict]:
    ahora = ahora_chile().strftime("%Y-%m-%d %H:%M")
    filas = []
    for _, r in df.iterrows():
        raw = a_raw(r, fuente)
        if not raw["job_url"] or not raw["title"]:
            continue
        filas.append({
            "url": raw["job_url"], "titulo": raw["title"], "empresa": raw["company"],
            "ubicacion": raw["location"], "publicada": raw["date_posted"], "fuente": fuente,
            "clave": clave_oferta(raw["title"], raw["company"], raw["location"]),
            "clave_base": base_oferta(raw["title"], raw["company"]),
            "ciudad": ciudad_de(raw["location"]),
            "raw": json.dumps(raw, ensure_ascii=False), **clasificar(raw),
            "busqueda": busqueda, "detectada_en": ahora,
        })
    return filas


REMOTO = "Chile (remoto)"


def consulta(sitio: str, termino: str, lugar: str, resultados: int | None = None, dias: int | None = None) -> dict:
    """Parámetros de scrape_jobs para cada fuente. Indeed filtra por horas exactas (24 por día); Glassdoor solo por días
    enteros y descarta su propio día límite, así que se le pide uno más para incluir "ayer"."""
    dias = dias or config.MAX_ANTIGUEDAD_DIAS.get(sitio, 1)
    remoto = lugar == REMOTO
    kw = dict(
        site_name=[sitio],
        search_term=f"{termino} remoto" if remoto else termino,
        location="Chile" if remoto else lugar,
        results_wanted=resultados or (config.RESULTADOS_LINKEDIN if sitio == "linkedin" else config.RESULTADOS_POR_BUSQUEDA),
        hours_old=24 * (dias + 1 if sitio == "glassdoor" else dias), verbose=0,
    )
    if sitio == "indeed":
        kw["country_indeed"] = "Chile"
    elif sitio == "glassdoor":
        kw["country_indeed"] = "usa"   # JobSpy no tiene dominio Glassdoor para Chile: rodeo vía glassdoor.com
        # sin esto el listado llega SIN descripción y no se puede revisar experiencia ni nivel (ver NOTAS.md, 21-10).
        # En Glassdoor el detalle va por el mismo endpoint /graph del listado y pide uno por cada 25 ofertas.
        kw["fetch_description"] = True
    elif sitio == "linkedin" and config.LINKEDIN_PESE_A_ROBOTS:
        # Se pide el detalle solo si config.LINKEDIN_PESE_A_ROBOTS es True (riesgo aceptado: ver PRODUCT.md).
        # Es una solicitud por oferta; si falla, la oferta llega sin texto y queda en 'sin_descripcion'.
        kw["fetch_description"] = True
    return kw


def _termino_recordado_404(con, sitio, termino) -> bool:
    fila = con.execute("SELECT hasta FROM terminos_no_disponibles WHERE sitio = ? AND termino = ?",
                       (sitio, termino)).fetchone()
    return bool(fila and fila["hasta"] >= datetime.now().strftime("%Y-%m-%d"))


def _recordar_404(con, sitio, termino):
    hasta = (datetime.now() + timedelta(days=config.DIAS_RECORDAR_404)).strftime("%Y-%m-%d")
    con.execute("INSERT OR REPLACE INTO terminos_no_disponibles VALUES (?, ?, ?)", (sitio, termino, hasta))
    con.commit()


def _terminos_portal(sitio):
    return {"bne": config.TERMINOS_BNE, "trabajando": config.TERMINOS_TRABAJANDO,
            "chiletrabajos": config.TERMINOS_CHILETRABAJOS, "laborum": config.TERMINOS_LABORUM,
            "chumi": config.TERMINOS_CHUMI}[sitio]


def _es_candidata(raw: dict) -> bool:
    """Una oferta nueva cuyo listado (recortado) todavía puede resultar útil con el detalle: ya sirve, o es un rol
    puente al que solo le faltan señales (que el texto completo puede aportar). Lo demás (senior, práctica, fuera de
    zona...) no cambia con más texto."""
    cl = clasificar(raw)
    return cl["categoria"] == "principal" or cl["razon"].startswith("rol puente con")


def _buscar_portal(con, sitio, st, avisos, cliente, robots, ahora: datetime | None = None, dias: int | None = None,
                   tele: dict | None = None) -> int:
    """BNE / Trabajando / Chiletrabajos: lista términos, deja fuera las antiguas, abre el detalle de las nuevas
    candidatas (con tope) y guarda. tele: contadores pasivos de la corrida (aquí solo se anotan los listados vacíos;
    las solicitudes las anotan el cliente y el gestor de robots.txt)."""
    mod, nombre = PORTALES[sitio], config.NOMBRE_FUENTE[sitio]
    ahora, dias = ahora or ahora_chile(), dias or config.MAX_ANTIGUEDAD_DIAS.get(sitio, 1)
    terminos = _terminos_portal(sitio)
    frames, seguidos, sin_pagina, descartados = [], 0, [], set()   # descartados: fallaron o dieron 0 en esta corrida
    for i, termino in enumerate(terminos, start=1):
        if termino in descartados:
            continue
        if sitio == "trabajando" and _termino_recordado_404(con, sitio, termino):
            sin_pagina.append(termino)
            continue
        try:
            df = mod.listar(termino, cliente, robots)
        except Bloqueo as e:
            avisos.append(f"⚠ {nombre} se detuvo: {e}. No se reintenta ni se esquiva; revisa el sitio a mano.")
            break
        except NoEncontrada:
            _recordar_404(con, sitio, termino)
            sin_pagina.append(termino)
            descartados.add(termino)
            _say(f"  ⚠ [{sitio} {i}/{len(terminos)}] {termino}: sin página en el sitio "
                 f"(se recuerda {plural(config.DIAS_RECORDAR_404, 'día', 'días')}; se descarta en esta corrida)")
            continue
        except ErrorFuente as e:
            st["errores"] += 1
            seguidos += 1
            descartados.add(termino)
            _say(f"  ⚠ [{sitio} {i}/{len(terminos)}] {termino}: error ({e}); se descarta en esta corrida")
            if seguidos >= config.ERRORES_SEGUIDOS_PARA_ABORTAR:
                avisos.append(f"⚠ {nombre}: {seguidos} errores seguidos; se dejó de insistir en esta corrida.")
                break
            continue
        seguidos = 0
        if tele is not None:
            telemetria.anotar_si_vacio(tele, df)            # tolerante: con df None o raro no lanza
        if df is None or len(df) == 0:
            descartados.add(termino)
            _say(f"  ⚠ [{sitio} {i}/{len(terminos)}] {termino}: 0 resultados; se descarta en esta corrida")
            continue
        df, antiguas = recientes(df, sitio, ahora, dias)   # antes de clasificar y de abrir detalles
        st["encontradas"] += len(df)
        st["antiguas"] = st.get("antiguas", 0) + antiguas
        _say(f"  [{sitio} {i}/{len(terminos)}] {termino}: {plural(len(df), 'encontrada', 'encontradas')}"
             + (f" ({plural(antiguas, 'antigua omitida', 'antiguas omitidas')})" if antiguas else ""))
        frames.append(df)
    if sin_pagina:
        avisos.append(f"{nombre}: sin página para {', '.join(sin_pagina)}")
    if not frames:
        return 0

    # una fila por URL; las ya guardadas no se vuelven a pedir ni a clasificar
    filas = {}
    for df in frames:
        for r in df.to_dict("records"):
            filas.setdefault(r["job_url"], r)
    conocidas = {u for (u,) in con.execute("SELECT url FROM ofertas")}
    nuevas = [r for u, r in filas.items() if u not in conocidas]
    # una candidata que resultó antigua al abrir su detalle (Chumi: la fecha solo viene ahí) no se vuelve a abrir
    excluir = {r["job_url"] for r in nuevas if _termino_recordado_404(con, sitio, r["job_url"])}
    candidatas = [] if getattr(mod, "SIN_DETALLE", False) else [   # Laborum: el listado ya trae el texto completo
        r for r in nuevas if r["job_url"] not in excluir and _es_candidata(a_raw(r, sitio))]
    candidatas.sort(key=lambda r: texto(r.get("date_posted")), reverse=True)

    # detalle de las que alcanzan; las demás candidatas no se guardan (quedan para la próxima corrida)
    pendientes, cerradas, detenido = 0, 0, False
    for n, r in enumerate(candidatas):
        if detenido or n >= config.MAX_DETALLES[sitio]:
            excluir.add(r["job_url"])
            pendientes += 1
            continue
        try:
            det = mod.detalle(r["job_url"], cliente, robots)
        except Bloqueo as e:
            avisos.append(f"⚠ {nombre} se detuvo al abrir un detalle: {e}. No se reintenta ni se esquiva.")
            detenido = True
            excluir.add(r["job_url"])
            pendientes += 1
            continue
        except ErrorFuente as e:
            st["errores"] += 1
            _say(f"  ! [{sitio}] detalle: {e}")
            excluir.add(r["job_url"])
            pendientes += 1
            continue
        if not mod.completar(r, det):      # el sitio dice que ya no está vigente
            excluir.add(r["job_url"])
            cerradas += 1
        elif antiguedad(a_raw(r, sitio), ahora, dias) == "antigua":     # la fecha llegó con el detalle
            excluir.add(r["job_url"])
            st["antiguas"] = st.get("antiguas", 0) + 1
            _recordar_404(con, sitio, r["job_url"])
    if pendientes:
        avisos.append(f"{nombre}: {plural(pendientes, 'candidata espera', 'candidatas esperan')} a la próxima corrida "
                      "(tope de detalles por corrida)")
    if cerradas:
        avisos.append(f"{nombre}: {cerradas} avisos ya vencidos o finalizados, omitidos")

    guardar_filas = [r for u, r in filas.items() if u not in excluir]
    out = procesar(pd.DataFrame(guardar_filas, columns=mod.COLUMNAS), f"{sitio} | portal", sitio)
    nuevas_rel = guardar(con, out)
    st["relevantes"] += nuevas_rel
    st["sin_chile"] += sum(f["razon"].startswith("ubicación no reconocida") for f in out)
    return nuevas_rel


class _Vigia429(logging.Handler):
    """JobSpy no lanza error ante un 429: solo lo registra en su logger ("LinkedIn response status code 429"). Aquí se
    anota, para dejar esa fuente el resto de la corrida (como los portales: ante 429 no se insiste)."""
    def __init__(self):
        super().__init__(logging.ERROR)
        self.frenadas = set()

    def emit(self, registro):
        if re.search(r"\b429\b", registro.getMessage()):
            self.frenadas.add(registro.name.split(":", 1)[-1].lower())


_VIGIA_429 = _Vigia429()


def _vigilar_429(limpiar: bool = True):
    """Después de importar jobspy (sus loggers ya tienen el handler de consola, que sigue escribiendo en docker logs).
    «Explorar» no limpia: si la búsqueda normal ya recibió un 429 de Indeed, tampoco insiste."""
    if limpiar:
        _VIGIA_429.frenadas.clear()
    for nombre in ("LinkedIn", "Glassdoor", "Indeed", "JobSpy:LinkedIn", "JobSpy:Glassdoor", "JobSpy:Indeed",
                   "JobSpy", "jobspy"):
        registro = logging.getLogger(nombre)
        if _VIGIA_429 not in registro.handlers:
            registro.addHandler(_VIGIA_429)


def _pausa_jobspy(sitio: str) -> float:
    rango = config.PAUSA_JOBSPY.get(sitio)
    return random.uniform(*rango) if rango else config.PAUSA_ENTRE_BUSQUEDAS


def _intercalar(plan: list, sitio: str) -> list:
    """Reparte las consultas de `sitio` entre los turnos de las demás fuentes: un turno de `sitio`, otra fuente, otro
    turno de `sitio`, etc. Así no se piden todas seguidas (LinkedIn respondió 429 con ráfagas). Cada turno de `sitio`
    tiene el mismo tamaño, redondeado hacia arriba, para que todas quepan en la corrida."""
    propias = [p for p in plan if p[0] == sitio]
    otras = [p for p in plan if p[0] != sitio]
    if not propias or not otras:
        return plan
    bloques = []                                    # bloques consecutivos de una misma fuente, en orden
    for p in otras:
        if bloques and bloques[-1][0][0] == p[0]:
            bloques[-1].append(p)
        else:
            bloques.append([p])
    turno = -(-len(propias) // len(bloques))        # techo: caben todas en la corrida
    salida, pendientes = [], list(propias)
    for bloque in bloques:                          # turno de `sitio`, después el bloque de otra fuente
        salida += pendientes[:turno]
        pendientes = pendientes[turno:]
        salida += bloque
    return salida + pendientes


def _en_hilo(fn, *args):
    """Corre fn en otro hilo. La salida y el grupo son locales de hilo: el hilo nuevo hereda los del que lo lanza.
    Devuelve (hilo, resultado): el resultado queda en res["ok"] o res["error"] cuando termina el hilo."""
    salida_fn, grupo = getattr(salida_del_hilo, "fn", salida), getattr(grupo_del_hilo, "id", None)
    res = {}
    def correr():
        salida_del_hilo.fn, grupo_del_hilo.id = salida_fn, grupo
        try:
            res["ok"] = fn(*args)
        except Exception as e:
            res["error"] = e
    hilo = threading.Thread(target=correr, name=fn.__name__)
    hilo.start()
    return hilo, res


def _portales(ruta_db, activos, stats, avisos, tele, ahora, ventanas) -> int:
    """BNE, Trabajando, Chiletrabajos, Chumi y Laborum, en orden, en su propio hilo. Tiene su propia conexión a la base
    (sqlite no se comparte entre hilos). Un fallo de un portal no corta a los demás."""
    con = _abrir(ruta_db)
    cliente, robots, total = ClienteHTTP(), GestorRobots(USER_AGENT_HTTP), 0
    try:
        for sitio in activos:
            anotar = (lambda status, t=tele[sitio]: telemetria.anotar_status(t, status))
            cliente.al_responder = robots.al_responder = anotar       # el robots.txt de cada sitio cuenta para él
            try:                          # un fallo inesperado de un portal no corta la corrida ni deja de registrarla
                total += _buscar_portal(con, sitio, stats[sitio], avisos, cliente, robots, ahora, ventanas[sitio],
                                        tele=tele[sitio])
            except Exception as e:
                stats[sitio]["errores"] += 1
                avisos.append(f"⚠ {config.NOMBRE_FUENTE[sitio]} falló: {type(e).__name__}: {e}. Se siguió con las demás.")
                _say(f"  ! [{sitio}] {type(e).__name__}: {e}")
    finally:
        con.close()
    return total


# Fuentes que se consultan pese a una regla del sitio (PRODUCT.md, «Decisiones de riesgo aceptado»):
# (fuente, flag de config.py que la mantiene encendida, la regla que se pasa por alto)
RIESGO_ACEPTADO = (("linkedin", "LINKEDIN_PESE_A_ROBOTS", "robots.txt"),
                   ("chumi", "CHUMI_PESE_A_TOS", "sus Condiciones de Uso"))


def advertencias_fuentes() -> list[dict]:
    """Estado de las fuentes con riesgo aceptado: [{fuente, flag, activa, texto}]. La página lo muestra siempre
    (/api/estado): activa = advertencia; apagada = «en pausa por decisión», no «sin resultados»."""
    salida_ = []
    for fuente, flag, regla in RIESGO_ACEPTADO:
        activa, nombre = bool(getattr(config, flag)), config.NOMBRE_FUENTE[fuente]
        salida_.append({"fuente": fuente, "flag": flag, "activa": activa,
                        "texto": f"{nombre} activo pese a {regla}" if activa
                        else f"{nombre} en pausa por decisión ({flag}=False en config.py)"})
    return salida_


def fuentes_activas() -> list[str]:
    """config.SITIOS menos las fuentes de riesgo aceptado cuyo flag está apagado. No muta config.SITIOS."""
    apagadas = {a["fuente"] for a in advertencias_fuentes() if not a["activa"]}
    return [s for s in config.SITIOS if s not in apagadas]


def buscar_ofertas(con, fuentes=None) -> int:
    from jobspy import scrape_jobs  # import aquí: los tests no lo necesitan
    _vigilar_429()
    aplicar_exclusiones(con)   # las exclusiones que Sofia guardó, antes de clasificar lo que llegue
    activas = fuentes_activas()
    sitios = activas if fuentes is None else [s for s in activas if s in fuentes]   # las marcadas
    en_pausa = [a for a in advertencias_fuentes() if not a["activa"] and a["fuente"] in config.SITIOS
                and (fuentes is None or a["fuente"] in fuentes)]

    ubic = leer_ubicaciones(con)
    lugares = list(ubic["lista"]) + ([REMOTO] if ubic["remoto"] else [])
    terminos_indeed = leer_puestos(con)     # la lista libre que el usuario edita, o la de config
    terminos_linkedin = leer_puestos_linkedin(con)
    terminos_glassdoor = leer_puestos_glassdoor(con)
    terminos_secundarios = leer_puestos_secundarios(con)
    plan = [(s, t, l) for s in sitios if s not in PORTALES
            for t in (terminos_indeed if s == "indeed"
                      else terminos_linkedin if s == "linkedin"
                      else terminos_glassdoor if s == "glassdoor"
                      else terminos_secundarios if s == "getonboard"
                      else [""] if s in APIS_REMOTAS else terminos_secundarios)
            for l in (["Chile"] if s in APIS_REMOTAS
                      else ubic["lista"] if s == "indeed"       # Indeed: sin la consulta remota
                      else config.UBICACIONES_SOLO.get(s, lugares))]
    # LinkedIn no va en ráfaga: sus consultas se intercalan con los turnos de las demás fuentes (ver _intercalar)
    for sitio in config.DISTANCIAR:
        plan = _intercalar(plan, sitio)
    stats = {s: {"encontradas": 0, "antiguas": 0, "relevantes": 0, "sin_chile": 0, "errores": 0} for s in sitios}
    # telemetría pasiva (solo contadores): JobSpy no expone sus solicitudes, se cuentan sus llamadas, también por ubicación
    tele = {s: (telemetria.contador("http") if s in PORTALES or s in APIS_REMOTAS
                else telemetria.contador("consulta", lugares)) for s in sitios}
    total = 0
    avisos = []
    for a in en_pausa:           # fuente omitida por decisión: se dice por qué, no que «no hubo resultados»
        avisos.append(f"{config.NOMBRE_FUENTE[a['fuente']]} no se consultó: desactivado en config.py ({a['flag']}=False)")
        print(f"[buscar] {avisos[-1]}", file=sys.stderr, flush=True)      # también en docker logs
    ahora = ahora_chile()
    inicio = ahora.strftime("%Y-%m-%d %H:%M")
    ventanas = ventanas_efectivas(con, ahora)
    ampliadas = [config.NOMBRE_FUENTE[s] for s in sitios if ventanas[s] > config.MAX_ANTIGUEDAD_DIAS.get(s, 1)]
    if ampliadas:
        avisos.append(f"Pasaron días sin buscar: ventana ampliada a {plural(max(ventanas.values()), 'día', 'días')} "
                      f"({', '.join(ampliadas)}) para no perder ofertas de ese hueco.")
    # una API sin clave (Jooble sin JOOBLE_KEY) no se consulta: se dice por qué, no que «no hubo resultados»
    sin_clave = {s for s in APIS_REMOTAS if hasattr(APIS_REMOTAS[s], "disponible") and not APIS_REMOTAS[s].disponible()}
    for s in sorted(sin_clave & set(sitios)):
        avisos.append(f"{config.NOMBRE_FUENTE[s]} no se consultó: falta la clave ({s.upper()}_KEY) en el entorno.")
    plan = [p for p in plan if p[0] not in sin_clave]
    # los portales van en su propio hilo mientras JobSpy y las APIs siguen aquí (ver _portales)
    activos = [s for s in sitios if s in PORTALES]      # sitios ya viene sin las fuentes apagadas (fuentes_activas)
    hilo_portales, res_portales = _en_hilo(
        _portales, con.execute("PRAGMA database_list").fetchone()[2], activos, stats, avisos, tele, ahora, ventanas
    ) if activos else (None, {})
    frenadas = set()
    descartados = set()          # (sitio, término, lugar) que fallaron o dieron 0 en esta corrida: no se repiten
    for n, (sitio, termino, lugar) in enumerate(plan, start=1):
        etiqueta = f"{termino} | {lugar}"
        st = stats[sitio]
        t = tele[sitio]
        if sitio in _VIGIA_429.frenadas:
            if sitio not in frenadas:
                frenadas.add(sitio)
                st["errores"] += 1
                avisos.append(f"⚠ {config.NOMBRE_FUENTE[sitio]} respondió 429 (demasiadas consultas): se dejó por el "
                              "resto de esta corrida. No se insiste.")
                _say(f"  ! [{sitio}] 429: se deja por esta corrida")
            continue
        if (sitio, termino, lugar) in descartados:
            continue
        try:
            if sitio in APIS_REMOTAS:
                df = APIS_REMOTAS[sitio].buscar(termino, config.RESULTADOS_POR_BUSQUEDA,
                                                al_responder=lambda status, t=t: telemetria.anotar_status(t, status))
            else:
                df = scrape_jobs(**consulta(sitio, termino, lugar, dias=ventanas[sitio]))
        except Exception as e:
            st["errores"] += 1
            descartados.add((sitio, termino, lugar))
            if sitio not in APIS_REMOTAS:             # las APIs ya anotaron cada solicitud con su status
                telemetria.anotar_excepcion(t, e, lugar)
            _say(f"  ⚠ [{sitio}] {etiqueta}: falló ({type(e).__name__}: {e}); se descarta en esta corrida")
            continue
        vacia = df is None or len(df) == 0
        if vacia:
            descartados.add((sitio, termino, lugar))
            _say(f"  ⚠ [{sitio}] {etiqueta}: 0 resultados; se descarta en esta corrida")
        if sitio in APIS_REMOTAS:
            if vacia:
                telemetria.anotar_vacia(t)
        else:
            telemetria.anotar_consulta(t, 0 if vacia else len(df), lugar)
        df, antiguas = recientes(df, sitio, ahora, ventanas[sitio])   # antes de clasificar: no se guardan ni cuentan
        filas = procesar(df, f"{sitio} | {etiqueta}", sitio)
        nuevas = guardar(con, filas)
        total += nuevas
        st["encontradas"] += len(df)
        st["antiguas"] += antiguas
        st["relevantes"] += nuevas
        st["sin_chile"] += sum(f["razon"].startswith("ubicación no reconocida") for f in filas)
        _say(f"  [{n}/{len(plan)}] {sitio} | {etiqueta}: {plural(len(df), 'encontrada', 'encontradas')}, "
             f"{plural(nuevas, 'nueva relevante', 'nuevas relevantes')}"
             + (f", {plural(antiguas, 'antigua omitida', 'antiguas omitidas')}" if antiguas else ""))
        time.sleep(_pausa_jobspy(sitio))

    if hilo_portales is not None:
        hilo_portales.join()
        if "error" in res_portales:           # no debería pasar: _portales atrapa cada portal; esto cubre la conexión
            avisos.append(f"⚠ Los portales fallaron: {type(res_portales['error']).__name__}: {res_portales['error']}")
        else:
            total += res_portales.get("ok", 0)

    _say("\nPor fuente (encontradas / relevantes nuevas / descartadas por no ser Chile / errores / antiguas omitidas):")
    for sitio, st in stats.items():
        if sitio in sin_clave:
            continue
        aviso = ""
        if st["encontradas"] and st["sin_chile"] == st["encontradas"]:
            aviso = "   <- ninguna reconocida como Chile: esta fuente no resuelve bien la ubicación"
        elif st["encontradas"] == 0 and st["errores"] == 0:
            aviso = "   <- sin resultados (¿bloqueo?)"
            avisos.append(f"{config.NOMBRE_FUENTE[sitio]}: sin resultados en esta corrida (¿bloqueo o términos sin oferta?).")
        _say(f"  {config.NOMBRE_FUENTE[sitio]}: {st['encontradas']} / {st['relevantes']} / "
              f"{st['sin_chile']} / {st['errores']} / {st['antiguas']}{aviso}")
    for a in avisos:
        _say("  " + a)
    detalle = {"fuentes": [{"fuente": config.NOMBRE_FUENTE[s], **st, "ventana_dias": ventanas[s], "telemetria": tele[s]}
                           for s, st in stats.items()],
               "ventana_dias": ventanas, "avisos": avisos}
    try:                                              # una línea por corrida en stderr (docker logs); solo contadores
        print(telemetria.resumen({config.NOMBRE_FUENTE[s]: tele[s] for s in stats}), file=sys.stderr, flush=True)
    except Exception:
        pass
    con.execute("INSERT INTO corridas (inicio, fin, nuevas, detalle, grupo) VALUES (?, ?, ?, ?, ?)",
                (inicio, ahora_chile().strftime("%Y-%m-%d %H:%M"), total, json.dumps(detalle, ensure_ascii=False),
                 getattr(grupo_del_hilo, "id", None)))
    con.commit()
    return total



# ------------------------------------------------------------------ datos para la página
def ofertas_para_pagina(con) -> dict:
    """Lo que muestra la página: ofertas principales (ordenadas), sin descripción, fuera de perfil, sospechosas y
    descartadas recientes."""
    def filas(sql, args=()):
        return [dict(r) for r in con.execute(sql, args)]

    def ordenadas(lista):
        lista.sort(key=lambda f: f["publicada"] or "", reverse=True)   # más recientes primero
        lista.sort(key=lambda f: (f["estado"] in ESTADOS_CERRADOS,
                                  ORDEN_PRIORIDAD.get(f["prioridad"], 9),
                                  ORDEN_MODALIDAD.get(f["modalidad"], 9)))
        return lista

    # una postulación en curso se ve siempre en Seguimiento, aunque una reclasificación la saque de 'principal'
    seguimiento = "estado IN ('postulada', 'entrevista')"
    principal = ordenadas([_con_prioridad_mostrada(f) for f in
                           filas(f"SELECT * FROM ofertas WHERE categoria = 'principal' OR {seguimiento}")])
    campos = "url, titulo, empresa, ubicacion, publicada, fuente, estado, detectada_en, razon, motivo"
    otra = f"NOT ({seguimiento})"              # las que ya están en principal no se repiten en otra lista
    # "Sin descripción" se trabaja igual que Ofertas (mismos campos y acciones): son ofertas que solo tú puedes revisar
    sin_descripcion = ordenadas([_con_prioridad_mostrada(f) for f in
                               filas(f"SELECT * FROM ofertas WHERE categoria = 'sin_descripcion' AND {otra}")])
    explorar = ordenadas([_con_prioridad_mostrada(f) for f in
                          filas(f"SELECT * FROM ofertas WHERE categoria = 'explorar' AND {otra}")])
    datos = {
        "principal": principal,
        "sin_descripcion": sin_descripcion,
        "explorar": explorar,
        "fuera_perfil": filas(f"SELECT {campos} FROM ofertas WHERE categoria = 'fuera_perfil' AND {otra} "
                              "ORDER BY detectada_en DESC"),
        "sospechosas": filas(f"SELECT {campos} FROM ofertas WHERE categoria = 'sospechosa' AND {otra} "
                             "ORDER BY detectada_en DESC"),
        "descartadas": filas(f"SELECT {campos} FROM ofertas WHERE categoria = 'descartada' AND {otra} "
                             f"ORDER BY detectada_en DESC, publicada DESC LIMIT {LIMITE_DESCARTADAS}"),
    }
    incluir_soporte = leer_ajuste(con, "soporte")["incluir"]
    if not incluir_soporte:     # oculto: el soporte sin decisión tuya se ve en "Fuera de perfil", como antes
        ocultas = [o for o in principal if o.get("tipo") == config.SOPORTE_TIPO and o["estado"] in ("nueva", "revisada")]
        datos["principal"] = [o for o in principal if o not in ocultas]
        datos["fuera_perfil"] = [{**{c.strip(): o.get(c.strip()) for c in campos.split(",")}, "razon": "soporte / helpdesk (oculto)"}
                                 for o in ocultas] + datos["fuera_perfil"]
    corridas = historial_corridas(con)
    for lista in datos.values():
        for o in lista:
            o["corrida_id"] = corrida_de(o.get("detectada_en"), corridas)
    historial = {}
    for r in con.execute("SELECT * FROM historial_estados ORDER BY id"):     # por id: nunca por la hora en texto
        historial.setdefault(r["url"], []).append(dict(r))
    for o in datos["principal"] + datos["sin_descripcion"] + datos["explorar"]:   # se gestionan con estado y fases
        o["en_fase_desde"] = en_fase_desde(historial.get(o["url"], []), o["estado"], o.get("fase") or "")
    datos["total_descartadas"] = con.execute(
        f"SELECT COUNT(*) FROM ofertas WHERE categoria = 'descartada' AND {otra}").fetchone()[0]
    datos["corridas"] = corridas
    datos["soporte_incluido"] = incluir_soporte
    return datos


def _como_lista(valor) -> list:
    return valor if isinstance(valor, list) else []


def _solapan(a: dict, b: dict) -> bool:
    return a["inicio"][:16] <= b["fin"][:16] and b["inicio"][:16] <= a["fin"][:16]


def _unir(partes: list[dict]) -> dict:
    """Una búsqueda a partir de sus filas en corridas. Con dos (normal + exploración), fuentes y avisos de ambas."""
    if len(partes) == 1:
        p = partes[0]
        return {"id": p["id"], "inicio": p["inicio"], "fin": p["fin"], "nuevas": p["nuevas"], "detalle": p["detalle"]}
    partes = sorted(partes, key=lambda p: p["explorar"])          # la normal primero: manda su detalle base
    detalle = dict(partes[0]["detalle"])
    for k in ("fuentes", "avisos"):
        detalle[k] = [x for p in partes for x in _como_lista(p["detalle"].get(k))]
    return {"id": max(p["id"] for p in partes), "inicio": min(p["inicio"] for p in partes),
            "fin": max(p["fin"] for p in partes), "nuevas": sum(p["nuevas"] for p in partes), "detalle": detalle}


def _busquedas(con) -> list[dict]:
    """Una entrada por búsqueda, la más reciente primero. «Buscar empleos» guarda la normal y la de remotos con el mismo
    grupo; las filas viejas (sin grupo) se juntan por solapamiento de minutos, una de cada tipo."""
    grupos = []           # cada grupo: lista de filas de una misma búsqueda
    por_id = {}           # grupo explícito -> su lista
    for r in con.execute("SELECT id, inicio, fin, nuevas, detalle, COALESCE(origen, '') AS origen, grupo "
                         "FROM corridas ORDER BY inicio DESC, id DESC"):
        try:
            detalle = json.loads(r["detalle"] or "{}")
        except ValueError:
            detalle = {}
        f = {"id": r["id"], "inicio": r["inicio"], "fin": r["fin"], "nuevas": r["nuevas"] or 0,
             "explorar": r["origen"] == "explorar", "grupo": r["grupo"],
             "detalle": detalle if isinstance(detalle, dict) else {}}
        if r["grupo"]:
            if r["grupo"] in por_id:
                por_id[r["grupo"]].append(f)
            else:
                por_id[r["grupo"]] = [f]
                grupos.append(por_id[r["grupo"]])
            continue
        def cabe(g):
            return all(p["explorar"] != f["explorar"] for p in g) and any(_solapan(p, f) for p in g)
        g = next((g for g in grupos if not any(p.get("grupo") for p in g) and cabe(g)), None)
        if g is None:
            grupos.append([f])
        else:
            g.append(f)
    return [_unir(g) for g in grupos]


def historial_corridas(con) -> list[dict]:
    """Las búsquedas registradas, la más reciente primero: {id, inicio, fin, nuevas, fuentes, avisos}."""
    return [{"id": b["id"], "inicio": b["inicio"], "fin": b["fin"], "nuevas": b["nuevas"],
             "fuentes": _como_lista(b["detalle"].get("fuentes")),
             "avisos": _como_lista(b["detalle"].get("avisos"))} for b in _busquedas(con)]


def corrida_de(detectada_en, corridas: list[dict]):
    """id de la corrida con inicio <= detectada_en <= fin (textos "AAAA-MM-DD HH:MM"); None si ninguna la cubre."""
    d = (detectada_en or "")[:16]
    if not d:
        return None
    for c in corridas:
        if c["inicio"] and c["fin"] and c["inicio"][:16] <= d <= c["fin"][:16]:
            return c["id"]
    return None


class ErrorDatos(Exception):
    """Pedido inválido desde la página: lleva el código HTTP que debe responder el servidor."""
    def __init__(self, codigo: int, mensaje: str, **extra):
        super().__init__(mensaje)
        self.codigo = codigo
        self.extra = extra          # datos para la respuesta, p. ej. url_existente en un 409


LIMITE_NOTAS = 5000
LIMITE_SUELDO_MANUAL = 100
ESTADOS_CON_FECHA = {"postulada", "entrevista"}


def _fecha_valida(valor) -> bool:
    """'' (sin fecha) o una fecha real AAAA-MM-DD."""
    if valor == "":
        return True
    if not isinstance(valor, str) or len(valor) != 10:
        return False
    try:
        return datetime.strptime(valor, "%Y-%m-%d").strftime("%Y-%m-%d") == valor
    except ValueError:
        return False


def _seguimiento(con, url) -> dict:
    fila = con.execute("SELECT estado, fase, fecha_postulacion FROM ofertas WHERE url = ?", (url,)).fetchone()
    if fila is None:
        raise ErrorDatos(404, "la oferta no existe")
    return {"estado": fila["estado"], "fase": fila["fase"] or "", "fecha_postulacion": fila["fecha_postulacion"] or ""}


def _fecha_no_futura(valor: str) -> bool:
    """'' o una fecha que no pasa de hoy en Chile (las fechas AAAA-MM-DD se comparan bien como texto)."""
    return valor == "" or valor <= ahora_chile().strftime("%Y-%m-%d")


def marcar(con, url: str, estado: str = None, restaurar: dict = None, fase: str = None, origen: str = None) -> dict:
    """Cambia el estado (y, si viene, la fase) de una oferta en UNA transacción y devuelve {anterior, actual} con estado,
    fase y fecha_postulacion, para poder deshacer. Queda en el historial con su origen.

    - origen: lo envía la página y solo puede ser tablero, lista o modal (otro valor o ninguno: 400). Al deshacer, el
      servidor registra 'deshacer' sin importar lo que llegue.
    - Al entrar a postulada/entrevista sin fecha, se pone la de hoy (hora de Chile). Ningún cambio posterior la borra.
    - Sin fase, la fase no cambia (compatible con lo anterior a la Fase C).
    - Deshacer: restaurar = {estado, fecha_postulacion, fase, si_actual: {estado, fecha_postulacion, fase}}. Deja
      exactamente lo anterior, pero SOLO si la oferta sigue como la dejó el cambio que se deshace (si_actual): si
      alguien la cambió entre medias, 409 y no se toca nada. La fase es opcional en restaurar (deshaceres de antes)."""
    if not isinstance(url, str) or not url:
        raise ErrorDatos(400, "falta la oferta")
    if restaurar is not None:
        if not isinstance(restaurar, dict) or not isinstance(restaurar.get("si_actual"), dict):
            raise ErrorDatos(400, "restaurar debe traer estado, fecha_postulacion y si_actual")
        for d in (restaurar, restaurar["si_actual"]):
            if d.get("estado") not in ESTADOS or not _fecha_valida(d.get("fecha_postulacion")):
                raise ErrorDatos(400, "estado o fecha no válidos en restaurar")
            if "fase" in d and d["fase"] not in FASES:
                raise ErrorDatos(400, "fase no válida en restaurar")
        if origen is not None and origen not in ORIGENES_DE_LA_PAGINA:
            raise ErrorDatos(400, "origen no válido")
        origen = "deshacer"
    else:
        if estado not in ESTADOS:
            raise ErrorDatos(400, "estado no válido")
        if fase is not None and fase not in FASES:
            raise ErrorDatos(400, "fase no válida")
        if origen not in ORIGENES_DE_LA_PAGINA:
            raise ErrorDatos(400, "origen no válido (tablero, lista o modal)")
    with transaccion(con):
        anterior = _seguimiento(con, url)
        if restaurar is not None:
            si_actual = restaurar["si_actual"]
            if any(anterior[k] != si_actual[k] for k in CAMPOS_HISTORIAL if k in si_actual):
                raise ErrorDatos(409, "la oferta cambió después; no se deshizo para no pisar ese cambio")
            actual = {"estado": restaurar["estado"], "fase": restaurar.get("fase", anterior["fase"]),
                      "fecha_postulacion": restaurar["fecha_postulacion"]}
        else:
            fecha = anterior["fecha_postulacion"]
            if estado in ESTADOS_CON_FECHA and not fecha:
                fecha = ahora_chile().strftime("%Y-%m-%d")
            actual = {"estado": estado, "fase": anterior["fase"] if fase is None else fase, "fecha_postulacion": fecha}
        _cambiar_seguimiento(con, url, anterior, actual, origen)
    return {"anterior": anterior, "actual": actual}


def marcar_estado(con, url: str, estado: str, origen: str) -> bool:
    """Compatibilidad: True si se cambió el estado; False si el estado no existe o la oferta no está."""
    try:
        marcar(con, url, estado, origen=origen)
        return True
    except ErrorDatos:
        return False


# lo que /api/nota escribe directo; la fecha de postulación va por _cambiar_seguimiento (queda en el historial)
COLUMNAS_NOTA_LIBRES = ["notas", "sueldo_manual", "prioridad_manual"]


def actualizar_seguimiento(con, url: str, cambios: dict) -> dict:
    """Actualización PARCIAL de lo que escribe la usuaria (solo las claves presentes). Devuelve la oferta guardada.
    El estado y la fase NO se cambian aquí (400): van por /api/marcar, para que haya un solo camino de escritura."""
    if not isinstance(url, str) or not url:
        raise ErrorDatos(400, "falta la oferta")
    if not isinstance(cambios, dict) or not cambios:
        raise ErrorDatos(400, "no hay nada que guardar")
    if "estado" in cambios or "fase" in cambios:
        raise ErrorDatos(400, "el estado y la fase se cambian con /api/marcar")
    validos = {"fecha_postulacion", *COLUMNAS_NOTA_LIBRES}
    desconocidos = set(cambios) - validos
    if desconocidos:
        raise ErrorDatos(400, "campos no permitidos: " + ", ".join(sorted(desconocidos)))
    for campo, valor in cambios.items():
        if not isinstance(valor, str):
            raise ErrorDatos(400, f"{campo} debe ser texto")
    if len(cambios.get("notas", "")) > LIMITE_NOTAS:
        raise ErrorDatos(400, f"las notas tienen más de {LIMITE_NOTAS} caracteres")
    if len(cambios.get("sueldo_manual", "")) > LIMITE_SUELDO_MANUAL:
        raise ErrorDatos(400, f"el sueldo tiene más de {LIMITE_SUELDO_MANUAL} caracteres")
    if "fecha_postulacion" in cambios and not _fecha_valida(cambios["fecha_postulacion"]):
        raise ErrorDatos(400, "la fecha debe ser AAAA-MM-DD")
    if "fecha_postulacion" in cambios and not _fecha_no_futura(cambios["fecha_postulacion"]):
        raise ErrorDatos(400, "la fecha de postulación no puede ser futura")
    if cambios.get("prioridad_manual", "") not in [""] + PRIORIDADES:
        raise ErrorDatos(400, "prioridad no válida")
    columnas = [c for c in COLUMNAS_NOTA_LIBRES if c in cambios]   # lista cerrada: nunca vienen del pedido tal cual
    with transaccion(con):
        anterior = _seguimiento(con, url)
        if columnas:
            con.execute(f"UPDATE ofertas SET {', '.join(c + ' = ?' for c in columnas)} WHERE url = ?",
                        [cambios[c] for c in columnas] + [url])
        if "fecha_postulacion" in cambios:
            _cambiar_seguimiento(con, url, anterior, {**anterior, "fecha_postulacion": cambios["fecha_postulacion"]}, "modal")
        fila = con.execute("SELECT url, estado, notas, fecha_postulacion, fase, sueldo_manual, prioridad_manual, "
                           "prioridad FROM ofertas WHERE url = ?", (url,)).fetchone()
    return _con_prioridad_mostrada(dict(fila))


# Descripción pegada a mano en una oferta de «Sin texto» (POST /api/descripcion). Solo cambia el texto de esa oferta y
# su clasificación; nunca estado, fase ni fecha, que van por _cambiar_seguimiento.
LIMITE_DESCRIPCION = 10_000


def pegar_descripcion(con, url: str, descripcion: str) -> dict:
    """Guarda el texto del aviso que Sofia copió a mano y reclasifica SOLO esa oferta con él. Si el texto cambia la
    decisión (p. ej. pide 3+ años), la oferta sale de «Sin texto» sola; si no, pasa a Ofertas."""
    if not isinstance(url, str) or not url:
        raise ErrorDatos(400, "falta la oferta")
    if not isinstance(descripcion, str):
        raise ErrorDatos(400, "la descripción debe ser texto")
    texto_ = descripcion.strip()
    if not texto_:
        raise ErrorDatos(400, "la descripción está vacía")
    if len(texto_) > LIMITE_DESCRIPCION:
        raise ErrorDatos(400, f"la descripción tiene más de {LIMITE_DESCRIPCION} caracteres")
    with transaccion(con):
        fila = con.execute("SELECT url, raw, categoria, fuente FROM ofertas WHERE url = ?", (url,)).fetchone()
        if not fila:
            raise ErrorDatos(404, "no existe la oferta")
        if fila["categoria"] != "sin_descripcion" or fila["fuente"] not in config.FUENTES_SIN_TEXTO:
            raise ErrorDatos(400, "esta oferta no está en «Sin texto»")
        raw = json.loads(fila["raw"])
        raw["description"] = texto_
        cl = clasificar(raw)
        con.execute("""UPDATE ofertas SET raw = :raw, categoria = :categoria, razon = :razon, tipo = :tipo,
                       prioridad = :prioridad, modalidad = :modalidad, contrato = :contrato, sueldo = :sueldo,
                       experiencia = :experiencia, motivo = :motivo WHERE url = :url""",
                    {**cl, "raw": json.dumps(raw, ensure_ascii=False), "url": url})
    return {"categoria": cl["categoria"], "razon": cl["razon"], "experiencia": cl["experiencia"]}


TIPO_MANUAL = "M: Manual"
MODALIDADES = ["", "Remoto", "Híbrido", "Presencial"]
LIMITE_TEXTO_CORTO = 200
LIMITE_URL = 2000


def _url_valida(url: str) -> bool:
    """Solo http/https con dominio: nada de javascript:, data:, file:, etc."""
    if len(url) > LIMITE_URL or any(c in url for c in " \t\r\n<>\"'"):
        return False
    partes = urlsplit(url)
    return partes.scheme in ("http", "https") and bool(partes.netloc)


def _revivir_descartada(con, antes, seguimiento: dict, datos: dict) -> dict:
    """Una postulación manual sobre una oferta que ya tenías descartada no crea una fila nueva: la revive con el estado,
    la fase y la fecha del formulario (o los que ya tenía, si el formulario no los trae), la devuelve a 'principal' y
    completa notas, sueldo y prioridad manual solo si estaban vacíos. El cambio queda en el historial como 'manual'."""
    url = antes["url"]
    estado = seguimiento["estado"]
    fecha = seguimiento["fecha_postulacion"] or antes["fecha_postulacion"] or ""
    if estado in ESTADOS_CON_FECHA and not fecha:
        fecha = ahora_chile().strftime("%Y-%m-%d")
    previo = {"estado": antes["estado"], "fase": antes["fase"] or "",
              "fecha_postulacion": antes["fecha_postulacion"] or ""}
    actual = {"estado": estado, "fase": seguimiento["fase"], "fecha_postulacion": fecha}
    _cambiar_seguimiento(con, url, previo, actual, "manual")
    # se completa solo lo que estaba vacío: lo que ya habías escrito no se pisa
    if datos.get("notas") and not (antes["notas"] or ""):
        con.execute("UPDATE ofertas SET notas = ? WHERE url = ?", (datos["notas"], url))
    if datos.get("sueldo_manual") and not (antes["sueldo_manual"] or ""):
        con.execute("UPDATE ofertas SET sueldo_manual = ? WHERE url = ?", (datos["sueldo_manual"], url))
    if datos.get("prioridad_manual") and not (antes["prioridad_manual"] or ""):
        con.execute("UPDATE ofertas SET prioridad_manual = ? WHERE url = ?", (datos["prioridad_manual"], url))
    if antes["categoria"] != "principal":
        con.execute("UPDATE ofertas SET categoria = 'principal' WHERE url = ?", (url,))
    guardada = dict(con.execute("SELECT * FROM ofertas WHERE url = ?", (url,)).fetchone())
    guardada.pop("raw", None)
    return {**_con_prioridad_mostrada(guardada), "actualizada": True}


def _resumen_oferta(fila) -> dict:
    """La oferta existente tal como la pide la página (para abrirla en su ficha), sin raw ni claves internas."""
    o = dict(fila)
    for k in ("raw", "clave", "clave_base"):
        o.pop(k, None)
    return _con_prioridad_mostrada(o)


def crear_oferta_manual(con, datos) -> dict:
    """POST /api/oferta/manual: una postulación que no vino de la búsqueda. Si la URL ya existe, o la misma oferta
    (título + empresa + ciudad) ya está con otra URL, no duplica: si estaba descartada, la revive (ver
    _revivir_descartada); si no, 409 con la URL existente. Sin URL, la clave es sintética ('manual:...'). La fuente es
    'manual': ni la búsqueda ni las reclasificaciones la modifican."""
    if not isinstance(datos, dict):
        raise ErrorDatos(400, "formato inválido")
    datos = dict(datos)
    # «Guardar de todas formas»: el usuario confirma que es otra oferta pese a cargo y empresa iguales (no es un campo)
    confirmar = datos.pop("confirmar_duplicada", False) is True
    permitidos = {"titulo", "empresa", "url", "ubicacion", "modalidad", "estado", "fecha_postulacion", "notas",
                  "fase", "sueldo_manual", "prioridad_manual"}
    extra = set(datos) - permitidos
    if extra:
        raise ErrorDatos(400, "campos no permitidos: " + ", ".join(sorted(extra)))
    if any(not isinstance(v, str) for v in datos.values()):
        raise ErrorDatos(400, "todos los campos deben ser texto")
    d = {k: v.strip() if k != "notas" else v for k, v in datos.items()}
    for campo in ("titulo", "empresa"):
        if not d.get(campo):
            raise ErrorDatos(400, f"falta {campo}")
    for campo in ("titulo", "empresa", "ubicacion"):
        if len(d.get(campo, "")) > LIMITE_TEXTO_CORTO:
            raise ErrorDatos(400, f"{campo} tiene más de {LIMITE_TEXTO_CORTO} caracteres")
    if d.get("url") and not _url_valida(d["url"]):
        raise ErrorDatos(400, "la URL debe empezar con http:// o https://")
    estado = d.get("estado") or "postulada"
    if estado not in ESTADOS:
        raise ErrorDatos(400, "estado no válido")
    if d.get("modalidad", "") not in MODALIDADES:
        raise ErrorDatos(400, "modalidad no válida")
    if d.get("fase", "") not in FASES:
        raise ErrorDatos(400, "fase no válida")
    if d.get("prioridad_manual", "") not in [""] + PRIORIDADES:
        raise ErrorDatos(400, "prioridad no válida")
    if not _fecha_valida(d.get("fecha_postulacion", "")):
        raise ErrorDatos(400, "la fecha debe ser AAAA-MM-DD")
    if not _fecha_no_futura(d.get("fecha_postulacion", "")):
        raise ErrorDatos(400, "la fecha de postulación no puede ser futura")
    if len(d.get("notas", "")) > LIMITE_NOTAS:
        raise ErrorDatos(400, f"las notas tienen más de {LIMITE_NOTAS} caracteres")
    if len(d.get("sueldo_manual", "")) > LIMITE_SUELDO_MANUAL:
        raise ErrorDatos(400, f"el sueldo tiene más de {LIMITE_SUELDO_MANUAL} caracteres")
    ahora = ahora_chile()
    fecha = d.get("fecha_postulacion", "")
    if estado in ESTADOS_CON_FECHA and not fecha:
        fecha = ahora.strftime("%Y-%m-%d")
    fila = {
        "url": d.get("url") or f"manual:{uuid.uuid4().hex}",
        "clave": clave_oferta(d["titulo"], d["empresa"], d.get("ubicacion", "")),
        "clave_base": base_oferta(d["titulo"], d["empresa"]), "ciudad": ciudad_de(d.get("ubicacion", "")),
        "titulo": d["titulo"], "empresa": d["empresa"], "ubicacion": d.get("ubicacion", ""),
        "publicada": "", "raw": json.dumps({"manual": True, **{k: d.get(k, "") for k in ("titulo", "empresa", "url", "ubicacion")}},
                                           ensure_ascii=False),
        "categoria": "principal", "razon": "", "tipo": TIPO_MANUAL, "prioridad": "", "modalidad": d.get("modalidad", ""),
        "contrato": "", "sueldo": "", "experiencia": "", "motivo": "Ingresada a mano",
        "busqueda": "manual", "detectada_en": ahora.strftime("%Y-%m-%d %H:%M"), "fuente": "manual",
        "notas": d.get("notas", ""), "sueldo_manual": d.get("sueldo_manual", ""), "prioridad_manual": d.get("prioridad_manual", ""),
    }
    # estado, fase y fecha NO van en el INSERT: los escribe _cambiar_seguimiento (alta en el historial, origen 'manual')
    seguimiento = {"estado": estado, "fase": d.get("fase", ""), "fecha_postulacion": fecha}
    assert not set(fila) & set(CAMPOS_HISTORIAL)
    with transaccion(con):
        existente = con.execute("SELECT * FROM ofertas WHERE url = ?", (fila["url"],)).fetchone()
        if existente is None:                     # la URL es nueva: ¿la misma oferta con otro enlace?
            otra = _url_duplicada(con, fila) or con.execute(
                "SELECT url FROM ofertas WHERE clave = ?", (fila["clave"],)).fetchone()
            if otra:
                existente = con.execute("SELECT * FROM ofertas WHERE url = ?",
                                        (otra if isinstance(otra, str) else otra[0],)).fetchone()
        if existente is not None:
            # una descartada no es un duplicado: se revive con lo que trae el formulario (y queda en el historial)
            if existente["estado"] in ("descartada", "rechazada") and estado not in ("descartada", "rechazada"):
                return _revivir_descartada(con, existente, seguimiento, d)
            resumen = _resumen_oferta(existente)
            if existente["url"] == fila["url"]:       # misma URL: no hay forma de guardar dos filas
                raise ErrorDatos(409, "ya tienes esa URL", url_existente=existente["url"], existente=resumen)
            if not confirmar:
                raise ErrorDatos(409, "ya tienes esa oferta (mismo cargo y empresa)", url_existente=existente["url"],
                                 existente=resumen, confirmable=True)
            # confirmada: la clave es UNIQUE, así que esta fila lleva un sufijo; la búsqueda la sigue reconociendo por clave_base
            fila["clave"] = f"{fila['clave']}|forzada:{uuid.uuid4().hex}"
        cols = list(fila)
        con.execute(f"INSERT INTO ofertas ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", [fila[c] for c in cols])
        _cambiar_seguimiento(con, fila["url"], None, seguimiento, "manual")
        guardada = dict(con.execute("SELECT * FROM ofertas WHERE url = ?", (fila["url"],)).fetchone())
    guardada.pop("raw", None)
    return _con_prioridad_mostrada(guardada)


# columnas que se exportan (lista cerrada: nunca raw, clave, clave_base ni busqueda)
COLUMNAS_EXPORTAR = ["titulo", "empresa", "ubicacion", "estado", "fecha_postulacion", "fase", "prioridad",
                     "prioridad_calculada", "prioridad_manual", "tipo", "modalidad", "contrato", "sueldo", "sueldo_manual",
                     "experiencia", "notas", "categoria", "razon", "fuente", "publicada", "detectada_en", "motivo", "url"]
ALCANCES_EXPORTAR = {
    "seguimiento": "estado IN ('revisada', 'postulada', 'entrevista')",
    "principal": "categoria = 'principal' OR estado IN ('postulada', 'entrevista')",
    "todas": "1 = 1",
}


def _sin_formula(valor) -> str:
    """Una celda que Excel/Sheets leería como fórmula (=, +, -, @, tab, CR al inicio) va con un apóstrofo delante."""
    s = "" if valor is None else str(valor)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


def exportar(con, formato: str, alcance: str):
    """(contenido en bytes, tipo, nombre de archivo) para GET /api/exportar."""
    if formato not in ("csv", "json"):
        raise ErrorDatos(400, "formato debe ser csv o json")
    if alcance not in ALCANCES_EXPORTAR:
        raise ErrorDatos(400, "alcance debe ser " + ", ".join(ALCANCES_EXPORTAR))
    filas = [_con_prioridad_mostrada(dict(r)) for r in con.execute(
        f"SELECT * FROM ofertas WHERE {ALCANCES_EXPORTAR[alcance]} ORDER BY detectada_en DESC, url")]
    filas = [{c: f.get(c) if f.get(c) is not None else "" for c in COLUMNAS_EXPORTAR} for f in filas]
    sello = ahora_chile().strftime("%Y%m%d-%H%M")
    if formato == "json":
        cuerpo = json.dumps({"formato": "job-tracker", "version": 1, "exportado_en": ahora_chile().strftime("%Y-%m-%d %H:%M"),
                             "alcance": alcance, "total": len(filas), "ofertas": filas}, ensure_ascii=False, indent=1)
        return cuerpo.encode("utf-8"), "application/json; charset=utf-8", f"ofertas_{alcance}_{sello}.json"
    salida = io.StringIO()
    escritor = csv.writer(salida, delimiter=";", quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    escritor.writerow(COLUMNAS_EXPORTAR)
    for f in filas:
        escritor.writerow([_sin_formula(f[c]) for c in COLUMNAS_EXPORTAR])
    # BOM: Excel en español abre bien las tildes; ";" es el separador que espera con coma decimal
    return ("﻿" + salida.getvalue()).encode("utf-8"), "text/csv; charset=utf-8", f"ofertas_{alcance}_{sello}.csv"


def _con_prioridad_mostrada(o: dict) -> dict:
    """'prioridad' pasa a ser la que se muestra (la manual si existe); la calculada queda en 'prioridad_calculada'."""
    o["prioridad_calculada"] = o.get("prioridad") or ""
    if o.get("prioridad_manual"):
        o["prioridad"] = o["prioridad_manual"]
    return o


def ultima_corrida(con):
    busquedas = _busquedas(con)
    return busquedas[0] if busquedas else None


def resumen(principal: list[dict]) -> str:
    def cuenta(campo):
        return ", ".join(f"{k} {v}" for k, v in Counter(f[campo] for f in principal).most_common())
    return (f"Tipo: {cuenta('tipo')}\nPrioridad: {cuenta('prioridad')}\n"
            f"Modalidad: {cuenta('modalidad')}")


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--reclasificar", action="store_true",
                    help="re-aplica config.py a las ofertas guardadas, sin buscar de nuevo")
    ap.add_argument("--reclasificar-dirigida", action="store_true",
                    help="re-aplica la clasificación solo a las ofertas de la regla elegida (--regla)")
    ap.add_argument("--simular", action="store_true", help="con --reclasificar-dirigida: muestra los cambios sin guardarlos")
    ap.add_argument("--regla", choices=sorted(SELECCIONES_DIRIGIDAS), default="soporte-sap",
                    help="con --reclasificar-dirigida: qué ofertas se revisan (por defecto soporte-sap)")
    args = ap.parse_args()

    con = conectar()
    if args.reclasificar_dirigida:
        cambios = reclasificar_dirigida(con, escribir=not args.simular, seleccion=SELECCIONES_DIRIGIDAS[args.regla])
        print(("SIMULACIÓN (no se guardó nada): " if args.simular else "Guardado: ")
              + plural(len(cambios), "oferta cambia", "ofertas cambian"))
        for c in cambios:
            a, d = c["antes"], c["despues"]
            print(f"  {c['titulo'][:60]} | {a['categoria']}/{a['razon'] or a['tipo'] + ' ' + a['prioridad']} -> "
                  f"{d['categoria']}/{d['razon'] or d['tipo'] + ' ' + d['prioridad']}")
        return
    if args.reclasificar:
        print("Reclasificando lo guardado con la configuración actual...")
        print("  " + ", ".join(f"{k}: {v}" for k, v in reclasificar(con).items()))
        return
    print("Buscando ofertas (varios minutos; se muestra el avance de cada búsqueda)...")
    nuevas = buscar_ofertas(con)
    principal = ofertas_para_pagina(con)["principal"]
    print(f"\nListo: {plural(nuevas, 'nueva relevante', 'nuevas relevantes')}. "
          f"{plural(len(principal), 'oferta', 'ofertas')} en total.\n{resumen(principal)}\n"
          "Míralas en la página: python servidor.py  (o docker compose up -d)")


if __name__ == "__main__":
    main()

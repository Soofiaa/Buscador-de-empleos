"""Autocierre: las postuladas con 30 días o más pasan solas a «No seleccionada» (rechazada), una vez por día de Chile,
con origen 'automatico' en el historial (base v9). Las no seleccionadas salen de Seguimiento y quedan en Descartadas."""
import json
import sqlite3
import sys
import threading
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import buscar
import servidor
from test_historial import correr_js
from test_servidor import pedir, puerto_libre

HOY = datetime(2026, 11, 30, 12, 0)


@pytest.fixture
def con(tmp_path, monkeypatch):
    monkeypatch.setattr(buscar, "ahora_chile", lambda: HOY)
    c = buscar.conectar(str(tmp_path / "t.db"))
    yield c
    c.close()


def oferta(con, url, estado, fecha="", fase="postulacion"):
    con.execute("INSERT INTO ofertas (url, clave, titulo, empresa, categoria, estado, fase, fecha_postulacion) "
                "VALUES (?, ?, 'QA', 'Acme', 'principal', ?, ?, ?)", (url, url, estado, fase, fecha))
    con.commit()


def historial(con, url, cuando, estado="postulada", origen="tablero"):
    con.execute("INSERT INTO historial_estados (url, estado_antes, fase_antes, fecha_antes, estado_nuevo, fase_nueva, "
                "fecha_nueva, cambiado_en, origen) VALUES (?, 'revisada', '', '', ?, 'postulacion', '', ?, ?)",
                (url, estado, cuando, origen))
    con.commit()


def estado(con, url):
    return con.execute("SELECT estado FROM ofertas WHERE url = ?", (url,)).fetchone()[0]


def test_limite_29_dias_no_cierra_y_30_si(con):
    oferta(con, "29", "postulada", "2026-11-01")
    oferta(con, "30", "postulada", "2026-10-31")
    assert buscar.cerrar_vencidas(con) == 1
    assert estado(con, "29") == "postulada" and estado(con, "30") == "rechazada"


def test_solo_postuladas_y_sin_fecha_no_se_cierra(con):
    for url, est in (("e", "entrevista"), ("r", "revisada"), ("n", "nueva"), ("d", "descartada")):
        oferta(con, url, est, "2026-01-01")
    oferta(con, "sin-fecha", "postulada", "")
    assert buscar.cerrar_vencidas(con) == 0
    assert [estado(con, u) for u in ("e", "r", "n", "d", "sin-fecha")] == ["entrevista", "revisada", "nueva", "descartada", "postulada"]


def test_queda_en_el_historial_como_automatico_sin_tocar_fase_ni_fecha(con):
    oferta(con, "a", "postulada", "2026-10-01", fase="postulacion")
    buscar.cerrar_vencidas(con)
    f = con.execute("SELECT estado, fase, fecha_postulacion FROM ofertas WHERE url = 'a'").fetchone()
    assert tuple(f) == ("rechazada", "postulacion", "2026-10-01")
    h = con.execute("SELECT estado_antes, estado_nuevo, origen FROM historial_estados WHERE url = 'a'").fetchall()
    assert [tuple(r) for r in h] == [("postulada", "rechazada", "automatico")]


def test_una_vez_al_dia_la_segunda_no_escribe(con):
    oferta(con, "a", "postulada", "2026-10-01")
    assert buscar.cerrar_vencidas(con) == 1
    oferta(con, "b", "postulada", "2026-10-01")          # llega después en el mismo día: espera a mañana
    cambios = con.total_changes
    assert buscar.cerrar_vencidas(con) == 0 and con.total_changes == cambios
    assert estado(con, "b") == "postulada"
    assert json.loads(con.execute("SELECT valor FROM ajustes WHERE clave = 'autocierre'").fetchone()[0]) == {"ultimo_dia": "2026-11-30"}


def test_al_dia_siguiente_vuelve_a_revisar(con, monkeypatch):
    oferta(con, "a", "postulada", "2026-10-31")          # 30 días justos hoy
    con.execute("INSERT OR REPLACE INTO ajustes (clave, valor) VALUES ('autocierre', ?)", (json.dumps({"ultimo_dia": "2026-11-29"}),))
    con.commit()
    assert buscar.cerrar_vencidas(con) == 1


def test_reabierta_cuenta_desde_el_historial_no_desde_la_fecha(con):
    # postuló hace meses, fue no seleccionada y Sofia la reabrió hace 3 días: no se vuelve a cerrar
    oferta(con, "a", "postulada", "2026-06-01")
    historial(con, "a", "2026-11-27T15:00:00+00:00")
    assert buscar.cerrar_vencidas(con) == 0 and estado(con, "a") == "postulada"


def test_el_historial_viejo_si_cierra(con):
    oferta(con, "a", "postulada", "2026-11-25")          # la fecha es reciente, pero lleva en 'postulada' desde octubre
    historial(con, "a", "2026-10-15T15:00:00+00:00")
    assert buscar.cerrar_vencidas(con) == 1


# ------------------------------------------------------------------ migración v8 -> v9
def test_migracion_v8_a_v9_conserva_el_historial_y_sus_protecciones(tmp_path):
    ruta = str(tmp_path / "v8.db")
    c = sqlite3.connect(ruta)
    c.execute("CREATE TABLE ofertas (url TEXT PRIMARY KEY, clave TEXT UNIQUE, titulo TEXT, empresa TEXT, ubicacion TEXT, "
              "publicada TEXT, raw TEXT, categoria TEXT, razon TEXT, tipo TEXT, prioridad TEXT, modalidad TEXT, contrato TEXT, "
              "sueldo TEXT, experiencia TEXT, motivo TEXT, estado TEXT DEFAULT 'nueva', busqueda TEXT, detectada_en TEXT, "
              "fuente TEXT DEFAULT 'indeed', clave_base TEXT, ciudad TEXT DEFAULT '', notas TEXT DEFAULT '', "
              "fecha_postulacion TEXT DEFAULT '', fase TEXT DEFAULT '', sueldo_manual TEXT DEFAULT '', prioridad_manual TEXT DEFAULT '')")
    c.execute("CREATE TABLE corridas (id INTEGER PRIMARY KEY AUTOINCREMENT, inicio TEXT, fin TEXT, nuevas INTEGER, detalle TEXT, "
              "origen TEXT DEFAULT 'manual', grupo TEXT)")
    c.execute("CREATE TABLE terminos_no_disponibles (sitio TEXT, termino TEXT, hasta TEXT, PRIMARY KEY (sitio, termino))")
    c.execute("CREATE TABLE ajustes (clave TEXT PRIMARY KEY, valor TEXT NOT NULL)")
    c.execute(buscar.DDL_HISTORIAL["historial_estados"].replace(", 'automatico'", ""))     # el CHECK de v8
    for nombre, ddl in buscar.DDL_HISTORIAL.items():
        if nombre != "historial_estados":
            c.execute(ddl)
    c.execute("INSERT INTO ofertas (url, clave, estado) VALUES ('a', 'a', 'postulada')")
    for i in range(3):
        c.execute("INSERT INTO historial_estados (url, estado_antes, fase_antes, fecha_antes, estado_nuevo, fase_nueva, "
                  "fecha_nueva, cambiado_en, origen) VALUES ('a', 'nueva', '', '', 'postulada', '', '', ?, 'tablero')",
                  (f"2026-10-0{i + 1}T00:00:00+00:00",))
    with pytest.raises(sqlite3.IntegrityError):
        c.execute("INSERT INTO historial_estados (url, estado_antes, fase_antes, fecha_antes, estado_nuevo, fase_nueva, "
                  "fecha_nueva, cambiado_en, origen) VALUES ('a', '', '', '', '', '', '', 'x', 'automatico')")
    c.execute("PRAGMA user_version = 8")
    c.commit()
    antes = c.execute("SELECT * FROM historial_estados ORDER BY id").fetchall()
    c.close()

    con = buscar.conectar(ruta)
    assert con.execute("PRAGMA user_version").fetchone()[0] == 9
    assert [tuple(r) for r in con.execute("SELECT * FROM historial_estados ORDER BY id")] == [tuple(r) for r in antes]
    assert {r[0] for r in con.execute("SELECT name FROM sqlite_master")} >= set(buscar.DDL_HISTORIAL)
    with buscar.transaccion(con):
        buscar._cambiar_seguimiento(con, "a", {"estado": "postulada", "fase": "", "fecha_postulacion": ""},
                                    {"estado": "rechazada", "fase": "", "fecha_postulacion": ""}, "automatico")
    assert con.execute("SELECT MAX(id), COUNT(*) FROM historial_estados").fetchone()[:] == (4, 4)   # el id sigue contando
    with pytest.raises(sqlite3.IntegrityError):                                           # los triggers volvieron
        con.execute("DELETE FROM historial_estados")
    con.close()
    con = buscar.conectar(ruta)                                                           # una segunda pasada no hace nada
    assert con.execute("SELECT COUNT(*) FROM historial_estados").fetchone()[0] == 4
    con.close()


def test_la_pagina_no_puede_mandar_el_origen_automatico(con):
    oferta(con, "a", "postulada", "2026-11-25")
    with pytest.raises(buscar.ErrorDatos):
        buscar.marcar(con, "a", "rechazada", origen="automatico")


# ------------------------------------------------------------------ servidor y página
def test_api_ofertas_cierra_y_lo_cuenta(tmp_path, monkeypatch):
    monkeypatch.setattr(buscar, "ahora_chile", lambda: HOY)
    ruta = str(tmp_path / "s.db")
    c = buscar.conectar(ruta)
    oferta(c, "a", "postulada", "2026-10-01")
    c.close()
    httpd = servidor.crear_servidor(servidor.Aplicacion(ruta, lambda con: 0), puerto_libre(), "127.0.0.1")
    threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    try:
        puerto = httpd.server_address[1]
        (s1, _, c1), (_, _, c2) = pedir(puerto, "GET", "/api/ofertas"), pedir(puerto, "GET", "/api/ofertas")
    finally:
        httpd.shutdown()
        httpd.server_close()
    d1, d2 = json.loads(c1), json.loads(c2)
    assert s1 == 200 and d1["autocerradas"] == 1 and d2["autocerradas"] == 0
    assert [o["estado"] for o in d1["principal"]] == ["rechazada"]


def test_no_seleccionadas_salen_de_seguimiento_y_quedan_en_descartadas():
    r = correr_js("""
      const datos = {corridas: [], principal: [
        {url: "rev", estado: "revisada"}, {url: "pos", estado: "postulada"}, {url: "ent", estado: "entrevista"},
        {url: "rec", estado: "rechazada"}, {url: "des", estado: "descartada"}]};
      const ver = p => listaDe(datos, p, {tipo: "todas"}).map(o => o.url);
      return {seg: ver("seguimiento"), desc: ver("descartadas_usuario"), col: columnaDe({estado: "rechazada"}),
              mover: movimientoTablero({estado: "postulada", fase: "postulacion"}, "R")};""")
    assert r["seg"] == ["rev", "pos", "ent"] and r["desc"] == ["rec", "des"]
    assert r["col"] == "R" and r["mover"] == {"estado": "rechazada", "fase": "postulacion"}   # la columna sigue recibiendo

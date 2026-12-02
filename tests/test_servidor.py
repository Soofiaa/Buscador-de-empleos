"""Servidor local de la página: rutas, seguridad (Host/Origin) y búsqueda en segundo plano."""
import http.client
import json
import re
import socket
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd
import pytest

import buscar
import servidor
from informe import PAGINA


def df_de(*filas):
    base = {"title": "", "company": "X", "location": "Santiago de Chile, RM, Chile", "description": "",
            "date_posted": None, "is_remote": False, "min_amount": None, "max_amount": None,
            "currency": "", "interval": ""}
    return pd.DataFrame([{**base, **f} for f in filas])


def puerto_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def srv(tmp_path):
    ruta = str(tmp_path / "t.db")
    con = buscar.conectar(ruta)
    buscar.guardar(con, buscar.procesar(df_de({"job_url": "http://qa", "title": "QA Tester", "is_remote": True}), "t"))
    con.close()
    liberar = threading.Event()

    def falsa(con):                               # búsqueda simulada: espera a que el test la libere
        buscar._say("Paso 1 de la búsqueda")
        liberar.wait(5)
        return 3

    app = servidor.Aplicacion(ruta, falsa)
    httpd = servidor.crear_servidor(app, puerto_libre(), "127.0.0.1")   # 0 no sirve: crear_servidor lo toma como "usar el de config"
    hilo = threading.Thread(target=httpd.serve_forever, daemon=True)
    hilo.start()
    yield app, httpd.server_address[1], liberar
    liberar.set()
    httpd.shutdown()
    httpd.server_close()


def pedir(puerto, metodo, ruta, cuerpo=None, cabeceras=None):
    c = http.client.HTTPConnection("127.0.0.1", puerto, timeout=5)
    cabs = cabeceras or {}
    if "X-JT-Token" not in cabs and ruta.startswith("/api/"):
        cabs["X-JT-Token"] = servidor.JT_TOKEN
    c.request(metodo, ruta, json.dumps(cuerpo) if cuerpo is not None else None, cabs)
    r = c.getresponse()
    datos = r.read()
    return r.status, r.getheader("Content-Type"), datos


def test_pagina_y_datos(srv):
    _, puerto, _ = srv
    st, tipo, cuerpo = pedir(puerto, "GET", "/")
    assert st == 200 and tipo.startswith("text/html") and b"Buscar empleos" in cuerpo
    st, _, cuerpo = pedir(puerto, "GET", "/api/ofertas")
    d = json.loads(cuerpo)
    assert st == 200 and [o["url"] for o in d["principal"]] == ["http://qa"]


def test_api_ofertas_trae_historial(srv):
    _, puerto, _ = srv
    d = json.loads(pedir(puerto, "GET", "/api/ofertas")[2])
    assert d["corridas"] == []                                            # sin búsquedas: historial vacío
    assert d["principal"][0]["corrida_id"] is None                        # -> "Antes del historial"


def test_la_pagina_no_carga_nada_de_afuera():
    assert not re.search(r"""(src|href)\s*=\s*["']?(https?:)?//""", PAGINA)
    assert "@import" not in PAGINA and "<link" not in PAGINA and "googleapis" not in PAGINA
    # el único url() permitido es el de las tipografías propias, servidas por /fuentes/ desde la lista blanca
    urls = re.findall(r"""url\(\s*["']?([^"')]+)""", PAGINA)
    assert urls and all(u.startswith("/fuentes/") and u[len("/fuentes/"):] in servidor.FUENTES for u in urls)
    assert 'aria-pressed' in PAGINA and "Agrupar: fuente" in PAGINA and "Agrupar: prioridad" in PAGINA and "por día detectado" not in PAGINA


def cabeceras(puerto, ruta):
    c = http.client.HTTPConnection("127.0.0.1", puerto, timeout=5)
    c.request("GET", ruta)
    r = c.getresponse()
    return r.status, dict(r.getheaders()), r.read()


def test_sirve_solo_las_tipografias_de_la_lista(srv):
    _, puerto, _ = srv
    for nombre, archivo in servidor.FUENTES.items():
        st, cab, cuerpo = cabeceras(puerto, "/fuentes/" + nombre)
        assert st == 200 and cab["Content-Type"] == "font/woff2" and cuerpo == archivo.read_bytes() and cuerpo[:4] == b"wOF2"
        assert "immutable" in cab["Cache-Control"] and cab["X-Content-Type-Options"] == "nosniff"
    for malo in ("/fuentes/OFL-outfit.txt", "/fuentes/SHA256SUMS.txt", "/fuentes/../servidor.py", "/fuentes/%2e%2e/servidor.py",
                 "/fuentes/", "/web/fuentes/outfit-latin-wght-normal-5.3.0.woff2"):
        assert cabeceras(puerto, malo)[0] == 404, malo


def test_csp_permite_solo_fuentes_propias_y_nada_externo(srv):
    """La CSP de la página lleva nonce y no tiene 'unsafe-inline' en script-src (M1). Las respuestas sin nonce (JSON,
    tipografías) no permiten ningún script ni estilo de bloque."""
    _, puerto, _ = srv
    csp = cabeceras(puerto, "/")[1]["Content-Security-Policy"]
    directivas = dict(d.strip().split(" ", 1) for d in csp.split(";"))
    nonce = re.search(r"'nonce-([^']+)'", csp).group(1)
    assert directivas == {"default-src": "'none'", "style-src": f"'nonce-{nonce}'", "style-src-attr": "'unsafe-inline'",
                          "script-src": f"'nonce-{nonce}'", "font-src": "'self'", "connect-src": "'self'",
                          "form-action": "'none'", "base-uri": "'none'"}
    assert "'unsafe-inline'" not in directivas["script-src"]
    for ruta in ("/api/estado", "/fuentes/outfit-latin-wght-normal-5.3.0.woff2"):
        csp_otra = cabeceras(puerto, ruta)[1]["Content-Security-Policy"]
        assert "script-src" not in csp_otra and "nonce" not in csp_otra


def test_cada_respuesta_de_la_pagina_lleva_su_propio_nonce(srv):
    """Dos cargas de / dan nonces distintos, y dentro de UNA respuesta el nonce de la CSP, del <style> y del <script>
    coinciden. Nonce y cuerpo salen de la misma respuesta (si no, el test compara peras con manzanas)."""
    _, puerto, _ = srv
    r1, r2 = cabeceras(puerto, "/"), cabeceras(puerto, "/")
    n1 = re.search(r"'nonce-([^']+)'", r1[1]["Content-Security-Policy"]).group(1)
    n2 = re.search(r"'nonce-([^']+)'", r2[1]["Content-Security-Policy"]).group(1)
    assert n1 != n2 and len(n1) >= 16
    for resp, nonce in ((r1, n1), (r2, n2)):
        cuerpo = resp[2].decode("utf-8")
        assert f'<script nonce="{nonce}">' in cuerpo and f'<style nonce="{nonce}">' in cuerpo
        assert "__JT_NONCE__" not in cuerpo


def test_estado_informa_el_total_de_ofertas(srv):
    _, puerto, _ = srv
    e = json.loads(pedir(puerto, "GET", "/api/estado")[2])
    assert e["total_ofertas"] == 1


def test_la_pagina_viene_de_web_y_el_dockerfile_la_copia():
    raiz = Path(__file__).resolve().parent.parent
    assert PAGINA == (raiz / "web" / "pagina.html").read_text(encoding="utf-8")
    docker = (raiz / "Dockerfile").read_text(encoding="utf-8")
    assert re.search(r"^COPY web/ \./web/$", docker, re.M), "la imagen debe incluir web/ (página y tipografías)"
    ignorados = (raiz / ".dockerignore").read_text(encoding="utf-8").split()
    assert not any(p.startswith("web") for p in ignorados)


def test_la_pagina_no_tiene_manejadores_en_el_html_ni_botones_de_fases_futuras():
    html = PAGINA.split("<script")[0]
    assert not re.search(r"<[a-z]+[^>]*\son[a-z]+\s*=", html, re.I)          # eventos solo con addEventListener / h()
    cuerpo = PAGINA.split("</style>")[1]           # el CSS original ya trae estilos para las fases siguientes; eso no es UI
    # Fase A trajo el detalle, "Gestionar proceso" y "Deshacer"; la B1, la postulación manual y exportar.
    # Importar (B2) no se hace; lo demás llega en fases posteriores.
    # «Métricas» (C3) y «Kanban» (C2) ya están hechas; por eso no figuran aquí
    for futuro in ("Importar", "/api/importar", "Redactor", "Automatización",
                   "badge-alertas", "Probar fuentes"):
        assert futuro not in cuerpo, futuro


def test_el_detalle_es_un_dialogo_accesible_y_las_notas_son_texto():
    script = PAGINA.split("<script")[1]
    for necesario in ('role: "dialog"', '"aria-modal": "true"', '"aria-labelledby": "detalle-titulo"', 'e.key === "Escape"',
                      'e.key !== "Tab"', "notas.value = o.notas", '"aria-haspopup": "dialog"', "restaurar: { ...cambio.anterior, si_actual: cambio.actual }"):
        assert necesario in script, necesario
    assert not re.search(r"\.(inner|outer)HTML|insertAdjacentHTML|document\.write", script)
    assert '"descartadas_usuario", "Descartadas"' in PAGINA and '"descartadas", "Descartadas por filtros"' in PAGINA


def test_la_correccion_de_contraste_tiene_interruptor_y_viene_encendida():
    assert PAGINA.count(':root[data-contraste="aa"][data-tema="') == 6
    assert 'id="contraste-aa"' in PAGINA                                       # el interruptor «Contraste reforzado»
    assert 'aplicarContraste(contrasteGuardado !== "normal")' in PAGINA         # encendido salvo que el usuario lo apague
    assert "--accion: #CA4570;" in PAGINA                                      # tema Girly Claro: acción con contraste base AA


def test_cambiar_estado_se_guarda(srv):
    _, puerto, _ = srv
    st, _, _ = pedir(puerto, "POST", "/api/marcar", {"url": "http://qa", "estado": "postulada", "origen": "lista"})
    assert st == 200
    d = json.loads(pedir(puerto, "GET", "/api/ofertas")[2])
    assert d["principal"][0]["estado"] == "postulada"
    assert pedir(puerto, "POST", "/api/marcar", {"url": "http://qa", "estado": "x", "origen": "lista"})[0] == 400
    assert pedir(puerto, "POST", "/api/marcar", {"url": "http://otra", "estado": "revisada", "origen": "lista"})[0] == 404   # Fase A: oferta inexistente = 404
    assert pedir(puerto, "POST", "/api/marcar", [1, 2])[0] == 400


def test_api_ia_con_cuerpo_lista_responde_400(srv):
    _, puerto, _ = srv
    st, _, cuerpo = pedir(puerto, "POST", "/api/ia", [1, 2])     # antes: AttributeError y la conexión se cortaba
    assert st == 400 and json.loads(cuerpo)["error"] == "formato inválido"


def test_rechaza_host_y_origen_no_locales(srv):
    _, puerto, _ = srv
    for cab in ({"Host": "evil.example.com"}, {"Origin": "https://evil.example.com"}):
        assert pedir(puerto, "GET", "/api/ofertas", None, cab)[0] == 403
        assert pedir(puerto, "POST", "/api/marcar", {"url": "http://qa", "estado": "revisada"}, cab)[0] == 403
    assert pedir(puerto, "GET", "/api/ofertas", None, {"Origin": f"http://127.0.0.1:{puerto}"})[0] == 200
    assert pedir(puerto, "GET", "/api/ofertas", None, {"Host": f"localhost:{puerto}"})[0] == 200


def test_origenes_extra_de_entorno(monkeypatch):
    monkeypatch.delenv("JT_ORIGENES_EXTRA", raising=False)
    assert servidor._origenes_extra() == ()
    monkeypatch.setenv("JT_ORIGENES_EXTRA", "100.102.130.51")
    assert servidor._origenes_extra() == ("100.102.130.51",)
    monkeypatch.setenv("JT_ORIGENES_EXTRA", " 100.102.130.51 , ejemplo.local ,,")
    assert servidor._origenes_extra() == ("100.102.130.51", "ejemplo.local")


def test_acepta_host_extra_declarado(srv, monkeypatch):
    _, puerto, _ = srv
    monkeypatch.setattr(servidor, "LOCALES", servidor.LOCALES + ("100.102.130.51",))
    assert pedir(puerto, "GET", "/api/ofertas", None, {"Host": "100.102.130.51:8765"})[0] == 200
    assert pedir(puerto, "GET", "/api/ofertas", None, {"Origin": "http://100.102.130.51:8765"})[0] == 200
    # un host no declarado sigue rechazado aunque la lista tenga extras
    assert pedir(puerto, "GET", "/api/ofertas", None, {"Host": "evil.example.com"})[0] == 403


def test_busqueda_en_segundo_plano_con_progreso_y_un_solo_hilo(srv):
    app, puerto, liberar = srv
    assert pedir(puerto, "POST", "/api/buscar", {})[0] == 202
    assert pedir(puerto, "POST", "/api/buscar", {})[0] == 409            # ya hay una en curso
    for _ in range(50):
        e = json.loads(pedir(puerto, "GET", "/api/estado")[2])
        if e["mensaje"].startswith("Paso 1"):
            break
        time.sleep(0.05)
    assert e["buscando"] is True and e["mensaje"] == "Paso 1 de la búsqueda"
    liberar.set()
    app.hilo.join(5)
    e = json.loads(pedir(puerto, "GET", "/api/estado")[2])
    assert e["buscando"] is False and "3 ofertas" in e["mensaje"] and e["error"] == ""
    assert buscar.salida is print                                         # se restauró la salida


def test_un_fallo_en_la_busqueda_no_bloquea_el_boton(tmp_path):
    def rota(con):
        raise RuntimeError("se cayó")
    app = servidor.Aplicacion(str(tmp_path / "t.db"), rota)
    assert app.iniciar_busqueda()
    app.hilo.join(5)
    assert app.estado["buscando"] is False and "se cayó" in app.estado["error"]
    assert app.iniciar_busqueda()                                         # se puede volver a intentar
    app.hilo.join(5)


def test_la_pagina_no_usa_innerhtml_con_datos():
    assert "innerHTML" not in PAGINA and "eval(" not in PAGINA
    assert "textContent" in PAGINA or "document.createTextNode" in PAGINA


def test_una_busqueda_real_vacia_queda_registrada_en_corridas(tmp_path, monkeypatch):
    monkeypatch.setattr(buscar.config, "SITIOS", [])
    monkeypatch.setattr(buscar.config, "UBICACIONES", [])
    con = buscar.conectar(str(tmp_path / "t.db"))
    import types, sys as _s
    _s.modules.setdefault("jobspy", types.SimpleNamespace(scrape_jobs=lambda **k: None))
    assert buscar.buscar_ofertas(con) == 0
    c = buscar.ultima_corrida(con)
    assert c and c["nuevas"] == 0 and c["detalle"]["fuentes"] == []


@pytest.mark.parametrize("n, texto", [(0, "0 ofertas relevantes nuevas"), (1, "1 oferta relevante nueva"), (2, "2 ofertas relevantes nuevas")])
def test_mensaje_de_fin_de_busqueda_en_singular_y_plural(tmp_path, n, texto):
    app = servidor.Aplicacion(str(tmp_path / "t.db"), lambda con: n)
    assert app.iniciar_busqueda()
    app.hilo.join(5)
    assert app.estado["mensaje"].startswith("Búsqueda terminada: " + texto + ".")


def test_la_pagina_ya_no_tiene_el_interruptor_de_soporte():
    """El soporte TI se muestra siempre en Ofertas: sin check en la página (la regla de backend queda en la base)."""
    script = PAGINA.split("<script")[1]
    assert "🛟 Incluir soporte TI / helpdesk" not in script and "/api/ajustes/soporte" not in script


def test_la_pagina_tiene_postulacion_manual_y_exportar_sin_enlace_falso():
    script = PAGINA.split("<script")[1]
    html = PAGINA.split("</style>")[1].split("<script")[0]
    assert 'id="btn-manual"' in html and 'id="btn-exportar-csv"' in html and 'id="btn-exportar-json"' in html
    assert '"/api/oferta/manual"' in script and '"/api/exportar?formato="' in script
    assert '"aria-labelledby": "manual-titulo-dialogo"' in script and "montarDialogo(tarjeta, origen, titulo)" in script
    # sin URL real (clave "manual:..."), ni el título es enlace ni aparece el botón ↗, en tarjeta y en vista compacta
    assert script.count('url !== "#" ? h("a", { class: "btn-enlace-externo"') == 2
    assert 'url !== "#" ? h("a", { class: "titulo"' in script and 'url !== "#" ? h("a", { class: "cargo-titulo"' in script


def test_la_pagina_tiene_el_boton_de_respaldo_y_el_compose_monta_la_carpeta():
    html = PAGINA.split("</style>")[1].split("<script")[0]
    assert 'id="btn-respaldo"' in html and 'id="estado-respaldo"' in html
    assert '"/api/respaldo", {}' in PAGINA.split("<script")[1]
    compose = (Path(__file__).resolve().parent.parent / "docker-compose.yml").read_text(encoding="utf-8")
    assert "JT_RESPALDOS=/respaldos" in compose
    montaje = [l for l in compose.splitlines() if l.strip().startswith("- ") and l.rstrip().endswith(":/respaldos")]
    assert len(montaje) == 1 and "C:/Users/sofia/Respaldos/job-tracker" in montaje[0] and "OneDrive" not in montaje[0]

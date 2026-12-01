"""Pruebas para las listas nuevas de ajustes (LinkedIn, Glassdoor, Secundarios) y el plan por fuente."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import buscar
import config
from test_servidor import pedir, puerto_libre


@pytest.fixture
def con(tmp_path):
    c = buscar.conectar(str(tmp_path / "t.db"))
    yield c
    c.close()


@pytest.mark.parametrize("fuente,clave,defecto,valido", [
    ("linkedin", "puestos_linkedin", config.TERMINOS_LINKEDIN, "qa senior"),
    ("glassdoor", "puestos_glassdoor", config.TERMINOS_GLASSDOOR, "devops jr"),
    ("secundarios", "puestos_secundarios", config.TERMINOS_SECUNDARIOS, "python django"),
])
def test_listas_terminos_crud_y_fallback(con, fuente, clave, defecto, valido):
    # 1. Leer por defecto
    leer_fn = getattr(buscar, f"leer_{clave}")
    guardar_fn = getattr(buscar, f"guardar_{clave}")
    
    assert leer_fn(con) == list(defecto)
    
    # 2. Guardar y leer
    guardar_fn(con, {"lista": [valido]})
    assert leer_fn(con) == [valido]
    
    # 3. Dato inválido cae al defecto
    with pytest.raises(buscar.ErrorDatos):
        guardar_fn(con, {"lista": ["a"]})
    assert leer_fn(con) == [valido]   # no se guardó el malo
    
    # 4. Dato dañado en la base cae al defecto
    con.execute("UPDATE ajustes SET valor = 'roto' WHERE clave = ?", (clave,))
    assert leer_fn(con) == list(defecto)


def test_plan_busqueda_por_fuente(con, monkeypatch):
    buscar.guardar_terminos(con, "puestos_linkedin", {"lista": ["linkedin term"]})
    buscar.guardar_terminos(con, "puestos_glassdoor", {"lista": ["glassdoor term"]})
    buscar.guardar_terminos(con, "puestos_secundarios", {"lista": ["secundario term"]})
    
    usados = []
    monkeypatch.setattr(config, "SITIOS", ["indeed", "linkedin", "glassdoor", "getonboard", "himalayas"])
    monkeypatch.setattr(config, "UBICACIONES", ["Santiago, Chile"])
    monkeypatch.setattr(config, "INCLUIR_REMOTO", True)
    monkeypatch.setattr(buscar, "_pausa_jobspy", lambda s: 0)
    monkeypatch.setattr(buscar.time, "sleep", lambda s: None)

    import types
    fake_jobspy = types.ModuleType("jobspy")
    fake_jobspy.scrape_jobs = lambda **kw: (usados.append((kw["site_name"][0], kw["search_term"], kw["location"])), buscar.pd.DataFrame())[1]
    monkeypatch.setitem(sys.modules, "jobspy", fake_jobspy)
    
    # Mock de APIs remotas
    monkeypatch.setattr(buscar.APIS_REMOTAS["getonboard"], "buscar", lambda t, r, al_responder=None: (usados.append(("getonboard", t, "Chile")), buscar.pd.DataFrame())[1])
    monkeypatch.setattr(buscar.APIS_REMOTAS["himalayas"], "buscar", lambda t, r, al_responder=None: (usados.append(("himalayas", t, "Chile")), buscar.pd.DataFrame())[1])
    
    buscar.buscar_ofertas(con)
    
    # Indeed usa términos guardados, con ubicación presencial (sin remoto)
    assert ("indeed", "analista de sistemas", "Santiago, Chile") in usados
    assert not any(u[0] == "indeed" and "remoto" in u[2] for u in usados)
    
    # LinkedIn usa su lista y ubicación remota/presencial
    assert ("linkedin", "linkedin term", "Santiago, Chile") in usados
    
    # Glassdoor usa su lista y solo Santiago
    assert ("glassdoor", "glassdoor term", "Santiago, Chile") in usados
    
    # Get on Board usa la lista secundaria (términos) y ubicación Chile
    assert ("getonboard", "secundario term", "Chile") in usados
    
    # Himalayas (otras APIs remotas) usa término "" y ubicación Chile
    assert ("himalayas", "", "Chile") in usados

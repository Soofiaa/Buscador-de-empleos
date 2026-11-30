"""Cuenta, SIN escribir, cuántas postuladas cerraría el autocierre hoy. Script de una vez, no desplegado."""
import sqlite3
import sys
from datetime import datetime

sys.path.insert(0, ".")
import buscar
from filtros import ZONA

con = sqlite3.connect(sys.argv[1])
con.row_factory = sqlite3.Row
post = con.execute("SELECT url, titulo, empresa, estado, fase, fecha_postulacion FROM ofertas WHERE estado = 'postulada'").fetchall()
hist = {}
for r in con.execute("SELECT h.* FROM historial_estados h JOIN ofertas o ON o.url = h.url "
                     "WHERE o.estado = 'postulada' ORDER BY h.id"):
    hist.setdefault(r["url"], []).append(dict(r))
hoy = buscar.ahora_chile().date()
cerrar, quedan, sin_fecha = [], [], []
for p in post:
    d = buscar.en_fase_desde(hist.get(p["url"], []), p["estado"], p["fase"] or "")
    if d:
        desde, fuente = datetime.fromisoformat(d).astimezone(ZONA).date(), "historial"
    else:
        try:
            desde, fuente = datetime.strptime(p["fecha_postulacion"], "%Y-%m-%d").date(), "fecha"
        except (ValueError, TypeError):
            sin_fecha.append(p)
            continue
    dias = (hoy - desde).days
    (cerrar if dias >= buscar.DIAS_AUTOCIERRE else quedan).append((dias, fuente, p))
print(f"Hoy en Chile: {hoy}")
print(f"Postuladas: {len(post)}  ->  se cerrarían {len(cerrar)}, siguen {len(quedan)}, sin fecha {len(sin_fecha)}")
print("\nSE CERRARÍAN:")
for dias, fuente, p in sorted(cerrar, key=lambda x: x[0], reverse=True):
    print(f"  {dias:4d} d ({fuente:9s}) {(p['titulo'] or '')[:55]:55s} | {(p['empresa'] or '')[:25]}")
print("\nSIGUEN POSTULADAS:")
for dias, fuente, p in sorted(quedan, key=lambda x: x[0], reverse=True):
    print(f"  {dias:4d} d ({fuente:9s}) {(p['titulo'] or '')[:55]:55s} | {(p['empresa'] or '')[:25]}")
if sin_fecha:
    print("\nSIN FECHA (no se tocan):")
    for p in sin_fecha:
        print(f"         {(p['titulo'] or '')[:55]:55s} | {(p['empresa'] or '')[:25]}")
con.close()

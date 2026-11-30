import sqlite3

con = sqlite3.connect('file:/datos/ofertas.db?mode=ro', uri=True)
con.row_factory = sqlite3.Row
for r in con.execute("SELECT h.id, h.cambiado_en, o.titulo, o.empresa, h.estado_antes, h.estado_nuevo, "
                     "h.fase_antes = h.fase_nueva AS fase_igual, h.fecha_antes = h.fecha_nueva AS fecha_igual "
                     "FROM historial_estados h JOIN ofertas o ON o.url = h.url WHERE h.origen = 'automatico' ORDER BY h.id"):
    print(r["id"], r["cambiado_en"], r["estado_antes"], "->", r["estado_nuevo"], "fase_igual", r["fase_igual"],
          "fecha_igual", r["fecha_igual"], "|", (r["titulo"] or "")[:45], "|", (r["empresa"] or "")[:20])
print("ajuste:", con.execute("SELECT valor FROM ajustes WHERE clave = 'autocierre'").fetchone()[0])
print("integrity:", con.execute("PRAGMA integrity_check").fetchone()[0], "| version:", con.execute("PRAGMA user_version").fetchone()[0])
con.close()

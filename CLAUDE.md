# job-tracker

Buscador de empleos personal de Sofia (Python + SQLite + página local). Responder SIEMPRE en español.

Al empezar una sesión, leer la sección "Estado actual" de `NOTAS.md`: línea base de la base de datos, lo que está
en producción, lo aprobado y lo pendiente.

## Reglas permanentes (no se negocian)
- Aprobación explícita en el chat antes de cualquier cambio importante: código que se despliega, base de datos,
  contenedor, configuración (~/.claude, settings.json), instalar algo. Una aprobación vale para ESE cambio.
- No leer correos. No ingresar credenciales. Solo herramientas gratuitas.
- Code no postula, no escribe cartas ni contacta empresas por Sofía; la app solo registra lo que ella hace.
- El repositorio de GitHub es privado; aun así se trabaja por reglas, nunca por listas de URLs.
- Commits locales con autor 82609823+Soofiaa@users.noreply.github.com y la línea Co-Authored-By.
- Nunca tocar la base real ni el contenedor real fuera del procedimiento de despliegue (skill `/desplegar`).
- Sofia usa la página mientras se trabaja: detenerse si algo antes ≠ después o si cambia el estado de una oferta.

## Estructura
- `buscar.py`: base de datos (conectar, migraciones, transaccion), búsqueda, seguimiento (marcar, nota, manual),
  historial de estados, exportar, autocierre de postuladas (`cerrar_vencidas`). `VERSION_DB = 9`. Una base con
  versión MAYOR detiene la app (`BaseMasNueva`) sin tocar el archivo.
- `telemetria.py`: telemetría pasiva de corridas, solo contadores por fuente en `corridas.detalle` (sin URLs ni
  términos; JobSpy se mide como consultas).
- `filtros.py`: clasificar (tipos A/B/S/M, SAP/ERP, soporte), sin_genero, plural, ahora_chile. Categorías:
  principal | sin_descripcion | fuera_perfil | sospechosa | descartada. `sin_descripcion` = oferta de una fuente sin
  texto (Glassdoor/Jooble/LinkedIn) que llegó vacía; experiencia y nivel los revisa Sofia en la página. LinkedIn pide
  el detalle con JobSpy (`fetch_description`) por decisión de Sofia (30-10-2026), aunque su robots.txt lo prohíbe.
  Otra excepción, por decisión de Sofia: `rellenar_aviso.desde_url` no revisa robots.txt solo para los portales de
  `rellenar_aviso.PORTALES_TRABAJO` (cuando ella pega un enlace a mano). Cualquier otro sitio sí se revisa.
- `config.py`: perfil, reglas de clasificación, rutas (`JT_DB`, `JT_RESPALDOS`).
- `servidor.py`: HTTP (ThreadingHTTPServer), rutas /api/*, Host/Origin locales, límites de cuerpo por ruta.
- `web/pagina.html`: la página (informe.PAGINA la lee). Funciones puras entre `// <puras>` y `// </puras>`.
- `respaldo.py`: respaldos (API de backup, sha256, retención 30). `unir_bases.py`: unión de una vez (exenta).
- Portales: `bne.py`, `trabajando.py`, `chiletrabajos.py`, `chumi.py`, `laborum.py` (Playwright, Chromium sin
  ventana, mismo User-Agent honesto), `getonboard.py`; red: `red.py`, `robots.py`, `geo.py`.
- APIs públicas de empleo remoto (sin autenticación, una solicitud por corrida): `himalayas.py`, `jobicy.py`,
  `remotefirstjobs.py`, `weworkremotely.py` (feed RSS), `arbeitnow.py` (filtra por región). Se listan en `buscar.APIS_REMOTAS`.
- `rellenar_linkedin.py`: script de una vez (30-10-2026) que trae la descripción de las postuladas de LinkedIn en «Sin texto».
- `exclusiones.py` y `puestos.py`: validación de las exclusiones y de la lista de puestos editables desde la página
  (`buscar.py` guarda en `ajustes`; `servidor.py` expone `/api/ajustes/*`).
  LinkedIn va por JobSpy (`config.SITIOS`); `linkedin.py` (endpoint de invitados) no está conectado, solo tiene tests.
- Computrabajo y Empleos Públicos rechazan a la app (403 incluso con navegador real): solo enlaces «Buscar a mano» en la
  página. Nunca se usa un User-Agent de navegador para pasar un bloqueo.
- `tests/`: pytest (incluye funciones puras de la página corridas con Node).
- Notas: `NOTAS.md` (estado actual y pendientes), `NOTAS_HISTORIAL.md` (historial completo de despliegues,
  decisiones y hallazgos), `REVERSION_FASE_A.md` (cómo volver atrás de cada despliegue). Skill de despliegue: `.claude/skills/desplegar/`.
- Scripts sueltos no desplegados: `diagnostico*.py`, `probar_*.py`, `prueba.py`.

## Pruebas
- `venv/Scripts/python.exe -m pytest -q` desde `job-tracker/`. Mostrar solo el resumen y los fallos.
- Todas en verde antes de cualquier commit. Pruebas nuevas para cada cambio.

## Reglas de código
- Página: todo el DOM con `h()`/`textContent`; nunca `innerHTML` con datos. CSP sin recursos externos
  (tipografías locales en `web/fuentes`, lista blanca).
- Base: escrituras con `transaccion(con)` (BEGIN IMMEDIATE); base ocupada → 503; errores de datos → `ErrorDatos`.
- **Solo `_cambiar_seguimiento()` escribe estado, fase y fecha_postulacion** (lo vigila tests/test_fase_c1.py).
- `historial_estados` es solo de agregado (triggers). Desde la v9 ya no es aditiva: `_migrar_v9` la reconstruyó para
  aceptar el origen `automatico`. Una migración que reconstruya `ofertas` o el historial debe recrear sus triggers
  (`buscar.DDL_HISTORIAL`).
- Orígenes del historial: tablero, lista, modal (los envía la página); manual, deshacer y automatico (los pone el servidor).
- Rutas y carpetas fijadas por configuración, nunca por un pedido. Límites de cuerpo por ruta (413).
- Singular/plural con `plural()` (Python) y `TXT`/`plural()` (JS).

## Docker
- Real: contenedor `jobtracker`, 127.0.0.1:8765, compose `name: job-tracker`, volumen `job-tracker_jt_datos`
  (nunca `down -v`), respaldos en `C:/Users/sofia/Respaldos/job-tracker` (fuera de OneDrive).
- Candidata: 127.0.0.1:8766, contenedor y volumen `jt_revision_<nombre>`, sobre una COPIA hecha con la API de
  backup en solo lectura. Se borra después del despliegue.
- Imágenes etiquetadas para volver atrás: fase0, faseA, soporte, genero, B1, respaldo (y la de cada despliegue).

## Formato de los reportes
Resultado, tabla antes/después (completa: conteos, sha256, integrity_check, tablas) y preguntas abiertas.
Sin recapitular los pasos. Las verificaciones críticas nunca se resumen ni se cortan.

# Compact instructions

Al compactar, conservar SIEMPRE y textual:
- la línea base de la base de datos (versión, conteos por tabla, postuladas, sha256 de la última referencia);
- las aprobaciones: qué está aprobado, qué espera aprobación y las preguntas abiertas sin respuesta;
- los commits (hash y tema) desde el último push, y las etiquetas de imagen;
- el estado de candidatas y contenedores (qué corre, en qué puerto, sobre qué copia);
- las reglas permanentes de arriba y cualquier regla nueva que Sofia haya dado en la sesión.
Se puede descartar: salidas de pruebas en verde, lecturas de archivos, exploraciones que no llevaron a nada.

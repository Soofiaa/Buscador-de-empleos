# Notas del proyecto: estado actual

Este archivo solo lleva el estado vigente, la línea base y lo pendiente. El historial completo de despliegues,
hallazgos y decisiones (desde el 13-10-2026) está en `NOTAS_HISTORIAL.md`. Si algo aquí no cuadra con ese historial,
manda lo más reciente y corrige la nota.

## Estado actual (se actualiza en cada despliegue; leer al empezar cada sesión)

### v9 y autocierre de postuladas (30-11-2026)
- **Qué hace:** las ofertas en «Postulada» con 30 días o más pasan solas a «No seleccionada» (`rechazada`), una vez
  por día de Chile, al cargar `/api/ofertas` (`buscar.cerrar_vencidas`). Cuenta desde el historial; sin historial,
  desde `fecha_postulacion`; sin fecha, no se cierra. Solo «Postulada» («En entrevista» no). Queda en el historial con
  origen `automatico`. Las «No seleccionada» salieron de Seguimiento y quedan en Descartadas. Commit `efca103`.
- **Base v9:** `_migrar_v9` reconstruye `historial_estados` para que su CHECK acepte `automatico` (mismas filas y
  mismos id). Desde la v9, volver a una imagen anterior exige restaurar la referencia de base previa: ver
  `REVERSION_FASE_A.md`, Caso 2.
- **Dónde está desplegada:** en ESTE PC (usuario `sofia`) el contenedor `jobtracker` corre la v9 desde el 30-11-2026.
  El autocierre cerró 16 postulaciones ese día: postuladas 47 → 31, `historial_estados` 782 → 798. En el OTRO PC no
  está desplegada.
- **Arreglo de la auditoría desplegado (30-11-2026, `main` `4aba1c4`):** imagen `job-tracker-jobtracker:latest` =
  `sha256:0a0a83f9018f…`, con `BaseMasNueva`. Una imagen anterior que abra esta base ya no la aparta: se detiene.
  Imagen anterior: `job-tracker:pre-fix-auditoria-20261130` (`1551c8a0fe95…`, v9 sin el arreglo).
- **Estado final real (30-11-2026, verificado contra el contenedor):** `healthy`, imagen `0a0a83f9018f…`,
  user_version 9, integrity_check ok, 11406 ofertas, 30 postuladas, 801 en `historial_estados`.
  **La base activa es el respaldo `ofertas_manual_20261130-181101.db` restaurado** (sha256
  `babb3a8573084e1da3580aa449771557801532b8f7cdc9883713752a1bce20cb`): en la prueba del Caso 2 la base en vivo se
  sobrescribió con la referencia v8 en vez de apartarse. El contenido no se perdió: el respaldo era de minutos antes
  y su sha256 es idéntico al de la referencia del despliegue del arreglo. Detalle completo en `REVERSION_FASE_A.md`.

- **Despliegue manual del paquete de búsqueda + arreglo de Laborum (30-11-2026, `main` `c7b0b34`):**
  - Imagen anterior etiquetada para volver atrás: `job-tracker:pre-busqueda-20261130` = `sha256:8fb6da04fe0e`
    (la del contenedor `jobtracker` antes de reconstruir).
  - Imagen nueva: `job-tracker-jobtracker:latest` = `sha256:03d6ae6a2450`, contenedor `jobtracker` `ceb350ed8062`,
    `healthy`, puerto 127.0.0.1:8765, volumen `job-tracker_jt_datos`.
  - Referencia fresca de la base en vivo (API de backup): `ofertas_manual_20261130-231719.db`, sha256
    `904729b70a22d0b8b558b5eb974c62ad6635414266656572ea6883c03e759bdd`, integridad ok, bytes 45080576,
    fecha 2026-11-30 23:17. Copia verificada dentro del volumen como
    `/datos/ofertas_ref_busqueda_20261130.db` (sha256 idéntico, dueño 1000:1000).
  - Verificaciones: PLAYWRIGHT_BROWSERS_PATH=/ms-playwright; grep -c BaseMasNueva en buscar.py = 3;
    puestos_linkedin presente en buscar.py; prueba de Laborum como usuario 1000:1000 con Chromium/Playwright -> ok;
    PRAGMA user_version = 9, integrity_check ok, ofertas 11457, postuladas 30, historial 805 (iguales a la referencia
    fresca), listado de /datos sin ningún *_antigua_*; /api/estado ok y GET /api/ajustes/puestos_linkedin devuelve la
    lista por defecto (con token). Reglas de /datos respetadas: nada copiado encima de ofertas.db, respaldo verificado
    por sha256 antes y después, dueño 1000:1000 tras la copia en el volumen.
- **Caso 2 PROBADO (30-11-2026)** en ida (v8) y vuelta (v9), con tres desviaciones registradas en
  `REVERSION_FASE_A.md`. De ahí salen tres reglas obligatorias para cualquier operación en `/datos`: apartar la base en
  vivo antes de poner una referencia, volver desde el archivo apartado, y dueño `1000:1000` antes de levantar.
- **Archivos del 30-11 en el volumen `/datos`:** `ofertas_manual_20261130-180359.db` (referencia del arreglo, v9) y
  `ofertas_ref_v8_20261130.db` (copia de la referencia pre-v9, v8, sha256 `855778db…16255a0`). La copia duplicada
  `ofertas_en_vivo_v8_20261130.db` se borró tras comprobar que su sha256 era idéntico.
- **Pendiente del despliegue del 30-11:** la referencia v8 (`ofertas_pre_autocierre_20261130.db`) se tomó con
  `shutil.copy` y no con la API de backup; la prueba del Caso 2 la validó igual (integrity_check ok, conteos
  esperados). Los scripts de root en `/tmp` del contenedor se fueron al recrearlo; queda solo `verif.py`, de la
  verificación final, que se va con la próxima recreación.

### Dos PCs: la base real está en el OTRO PC (10-11-2026)
- **Base real (con las ofertas y postulaciones):** en el otro PC (usuario `sofia`). Toda la línea base de
  «Producción y base» de abajo es de ESA base. Sus últimos respaldos son del 09-11-2026; en este PC solo están sus
  huellas, no los `.db`: `ofertas_auto_20261109-181551.db` sha256 `44b89c9033162efd9b93728ddd76e39eb137bd823577f93e99756a92403ae75f`
  y `ofertas_manual_20261109-184358.db` sha256 `47857587b4408280b0a8ed3d83954730b790729ae5d254ff67d15c88fc26366c`.
- **Este PC (usuario `Usuario`): instalación aparte con base NUEVA y vacía** (aprobado por Sofia el 10-11-2026).
  Contenedor `jobtracker` healthy en `127.0.0.1:8765`, `restart: unless-stopped`, volumen `job-tracker_jt_datos`.
  Imagen `job-tracker-jobtracker:latest` = `sha256:555485f86ec56fac18555c878ba4f2336437190e02ff9852fa5894ff9649c860`
  (commit `e33cdcb`, rama `main`). Base v7, integrity_check ok, sha256 `665ab666d842f4d1363790fb697f20d4bffd6c001122f4117a7029aab2c1a56e`;
  ofertas 0, corridas 0, historial_estados 0, alertas 0, pruebas_fuentes 0, terminos_no_disponibles 0, ajustes 4, postuladas 0.
  Respaldos en `C:/Users/Usuario/Respaldos/job-tracker` (vía `JT_RESPALDOS_HOST` en `.env`; el compose no cambió).
- No mezclar las dos bases. Para traer la real a este PC: respaldo con la API de backup en el otro PC, copiar el
  `.db` y su `.sha256`, verificar sha256 + integrity_check aquí y restaurarlo con aprobación explícita.
- Pendiente: `CLAUDE.md` y la skill `/desplegar` siguen con las rutas `C:/Users/sofia/...` del otro PC.

### Producción y base
- **Vigente: condiciones de empleo en la IA y estado «No seleccionada» (05-11-2026)**, commit `9667f39` (docs en `c2b14bc`;
  rama `feat/unificar-ofertas`, sin push). Imagen `job-tracker-jobtracker:latest` = `sha256:e6f203ebaa66cf7e423ed59c125c8ab9f00babdc36df8c004137c15c94782fc8`,
  healthy en `127.0.0.1:8765`. Imagen anterior para volver atrás: `job-tracker:pre-condiciones-empleo-20261105` (`sha256:4d94baf33fa6…`).
  Referencia: `ofertas_pre_condiciones_empleo_20261105.db` en `C:\Users\sofia\Respaldos\job-tracker-referencias\`, sha256
  `4857672B85C3F126A58C52BA1FE1A2992D586CA00019767EE4BB6DB55DD5D912`, integrity_check ok. Huellas ANTES y DESPUÉS: RESULTADO OK.
  Salida al detener: 0. Sin cambios de esquema. Sin candidata en 8766 (despliegue directo aprobado por Sofia).
- Anterior: autocompletado de LinkedIn por HTML de invitado (04-11-2026), commit `bf88ece` (rama `feat/unificar-ofertas`, con push).
  Imagen `job-tracker-jobtracker:latest` = `sha256:4d94baf33fa637963d3fbfa6b594327e5d54a6e3f01c75c92e1853e6a1401aa0`, healthy en `127.0.0.1:8765`. Imagen anterior para volver atrás: `job-tracker:pre_autocompletado_linkedin_20261104` (`sha256:32804954f45c6002208c8b1fe4cb697f7e33d5f64fe45010d1dd02e44cfb8361`).
  Referencia: `ofertas_pre_autocompletado_linkedin_20261104.db` en `C:\Users\sofia\Respaldos\job-tracker-referencias\`, sha256 `6D905D90340FB11CBC90DC2392010F601F293874F51905A3884E9A4E46A459EA`, integrity_check ok. Huellas ANTES y DESPUÉS: RESULTADO OK. Salida al detener: 0. Sin cambios de esquema.
  Pendiente: LinkedIn e Indeed siguen rechazando la lectura automática en algunos casos; el pegado de texto es la vía segura.
- Anterior: Vigente sin Viña del Mar en las ubicaciones de Indeed y Jooble (03-11-2026), commit `3e806ef`. Imagen `sha256:32804954…`, etiqueta `job-tracker:pre-vina-20261103`, referencia `ofertas_pre_vina_20261103.db` (`sha256:3d14f868…`).
- Anterior: Glassdoor solo en Santiago (03-11-2026), commit `259828e`. Imagen `sha256:e3759802…`, etiqueta `job-tracker:pre-glassdoor-santiago-20261103`.
- Anterior: LinkedIn con 10 resultados por consulta y ventana fija de 1 día (03-11-2026), commit `74bf1b1`. Imagen `sha256:a2784e23…`, etiqueta `job-tracker:pre-linkedin-10-20261103`.
- Anterior: sin «Explorar remotos» ni Jooble (02-11-2026), commit `4916a33`. Imagen `sha256:45890e25f7558239669b08f5571309ccd03fae469c674b70065e4fb5e1dad4f8`, etiqueta `job-tracker:pre-quitar-remotos-20261102`.
- Anterior: avisos ⚠ por término y lista de Trabajando sin 404 (02-11-2026), commit `f862ee9`.
  Imagen `job-tracker-jobtracker:latest` = `sha256:eaf44072515b99e41ffefe29f9044d5e114c995b9766915b49c9bbfd3f29a4c6`, healthy en `127.0.0.1:8765`. Imagen anterior para volver atrás: `job-tracker:respaldo-20261102`. Reversión en `REVERSION_FASE_A.md`.
  Referencia: `ofertas_pre_trabajando_terminos_20261102.db` en `C:\Users\sofia\Respaldos\job-tracker-referencias\`, sha256 `24e3ed80986999750c2e841ee235d9e938230e5d51bdb1f93986c072e354b84d`, integrity_check ok. Huellas ANTES y DESPUÉS: RESULTADO OK. Salida al detener: 0. Sin cambios de esquema.
- Anterior: aviso de robots.txt solo en portales de empleo (02-11-2026), commit `2eaa620`.
  Imagen `job-tracker-jobtracker:latest` = `sha256:d040818e4403cfc928d44a8386c23939656b14ceccbab66cc45aeb8531d69d97`. Imagen anterior: `job-tracker:pre-rellenar-robots-20261102` (`sha256:e99910a9473a205c2b65cb9924aa1b2901ac88da4710384bc18f8ade7cc3006a`).
  Referencia: `ofertas_pre_rellenar_robots_20261102.db` en `C:\Users\sofia\Respaldos\job-tracker-referencias\`, sha256 `41AA85F9471AC98CF7088C5FFFD854160671B51B5CF803AB4C55C06BE2C1879C`, integrity_check ok. Huellas ANTES y DESPUÉS: RESULTADO OK. Salida al detener: 0. Sin cambios de esquema.
- Anterior: avisos y errores por fuente en cada búsqueda del historial (02-11-2026), commit `6a83fab`.
  Imagen `job-tracker-jobtracker:latest` = `sha256:e99910a9473a205c2b65cb9924aa1b2901ac88da4710384bc18f8ade7cc3006a`,
  healthy en `127.0.0.1:8765`. Imagen anterior para volver atrás: `job-tracker:pre-avisos-historial-20261102` (`sha256:70ff4f4e6aed1d5dd9f10c852062fd42f4bcc97f28eac33d7420bb08239b1876`).
- Referencia: `ofertas_pre_avisos_historial_20261102.db` en `C:\Users\sofia\Respaldos\job-tracker-referencias\`, sha256 `21192B62C912A42B241A065CDA81C58EC636F8B90774277E9333E551C9723E45`, integrity_check ok.
  Huellas ANTES y DESPUÉS: RESULTADO OK, ninguna tabla cambió. Salida al detener: 0. Sin cambios de esquema.
- Anterior: remotos a la derecha de Ofertas y una sola búsqueda en el historial (02-11-2026), commit `e9ef00f`.- **Vigente: remotos a la derecha de Ofertas y una sola búsqueda en el historial (02-11-2026)**, commit `e9ef00f`
  (rama `feat/unificar-ofertas`, con push). Imagen `job-tracker-jobtracker:latest` = `sha256:70ff4f4e6aed1d5dd9f10c852062fd42f4bcc97f28eac33d7420bb08239b1876`,
  healthy en `127.0.0.1:8765`. Imagen anterior para volver atrás: `job-tracker:pre-unificar-20261102` (`sha256:cb958d1f…`).
- Referencia: `ofertas_pre_unificar_20261102.db` en `C:\Users\sofia\Respaldos\job-tracker-referencias\`, sha256 `1799E7F7…`, integrity_check ok.
  Huellas ANTES y DESPUÉS: la base de datos igual, salvo `corridas`, que tiene la columna nueva `grupo` (99 filas, sin
  valor en las anteriores; el contenido de las columnas viejas es idéntico). Salida al detener: 0.
  Cambio de esquema: `corridas.grupo` (ALTER TABLE idempotente, sin subir la versión).
- Anterior: ubicaciones editables (31-10-2026), commit `aeaae27`.
  Imagen `job-tracker-jobtracker:latest` = `sha256:729b662fffb18afb81c79ffe3b64eadc740fa8c7694c018741c3b9849ac4f64f`,
  healthy en `127.0.0.1:8765`. Imagen anterior para volver atrás: `job-tracker:pre-ubicaciones-20261031` (`sha256:6d225a25…`).
- Referencia: `ofertas_pre_ubicaciones_20261031.db` en `C:\Users\sofia\Respaldos\job-tracker-referencias\`, integrity_check ok.
  Huellas ANTES y DESPUÉS: OK, base sin cambios (v7, 7406 ofertas, 95 corridas, 471 en historial, 44 postuladas, 6 POR VERIFICAR).
  Salida al detener: 0. Sin cambios de esquema ni reclasificación.
- Anterior: textos de «Sin texto» (30-10-2026).
  Imagen `job-tracker-jobtracker:latest` = `sha256:6d225a25…` **sin cambio de imagen respecto a la anterior en el
  registro: la reconstrucción dio el mismo id**; healthy en `127.0.0.1:8765`. Imagen anterior para volver atrás:`n  `job-tracker:pre-ubicaciones-20261031` (`6d225a2500ce`).
- Referencia: `ofertas_pre_ubicaciones_20261031.db` (copia también en el volumen, borrada tras la prueba), integrity_check ok.
  Huellas ANTES y DESPUÉS: OK, base sin cambios (v7, 7406 ofertas, 95 corridas, 471 historial, 44 postuladas, 6 POR VERIFICAR).
  Salida al detener: 0. Sin cambios de esquema ni reclasificación.
- Despliegue previo: textos de «Sin texto» (30-10-2026), commit `7042206` sobre la descripción de LinkedIn (`2492207`,
  `f348b48`; rama `feat/unificar-ofertas`, con push). Imagen `job-tracker-jobtracker:latest` =
  `sha256:6d225a2500ce12ec49a064bda0decc682baec8d0a9b1f6634ce4d1039d9e976d`, healthy en `127.0.0.1:8765`.
- Imagen anterior para volver atrás: `job-tracker:pre-textos-sintexto` (`sha256:6ed8d23e…`).
- Referencia: `ofertas_pre_textos_sintexto_20261030.db`, sha256 `6b498bdd64ec816f857325a8a0237ada8c8246b858b505777d3b4d21bc6c923c`,
  integrity_check ok. Procedimiento de reversión en `REVERSION_FASE_A.md`.
- Cambios: LinkedIn trae la descripción con JobSpy (`fetch_description`, decisión de Sofia pese a robots.txt); modelo
  de Groq `qwen/qwen3.8-27b`; se quitó la regla «Sin push»; la página y el tutorial ya no dicen que LinkedIn nunca
  trae descripción. Sin cambios de esquema ni reclasificación.
- Línea base vigente (30-10-2026): v7; 7125 ofertas, 82 corridas, 460 filas en `historial_estados`, 6 ajustes, 27
  `terminos_no_disponibles`; 44 postuladas; 6 POR VERIFICAR. Salida al detener: `0`.
- **Cambio de base (30-10-2026, commit `33653be`):** `rellenar_linkedin.py` guardó la descripción en las 14 postuladas
  de LinkedIn de «Sin texto», solo en `raw.description`, sin reclasificar (siguen en `sin_descripcion`). Huella de
  `ofertas` ahora `b091d8ea…`; el resto de la línea base igual. Referencia de ese cambio:
  `ofertas_pre_rellenar_linkedin_20261030.db`. Reversión en `REVERSION_FASE_A.md`.
- Respaldos: cualquier cambio de base se hace con referencia sha256, huellas antes y después, y reversión probada en
  copia (puerto 8767), según el skill `/desplegar`.

### Sin desplegar
- **LinkedIn y Chumi como opt-in explícito, activos por defecto (12-11-2026, auditoría C1 + A1):** commit local en
  `main`, sin push ni despliegue. Flags nuevos en `config.py`, ambos en `True`: `LINKEDIN_PESE_A_ROBOTS` (LinkedIn se
  consulta pese a su robots.txt) y `CHUMI_PESE_A_TOS` (Chumi, pese a sus Condiciones de Uso). Con ambos en `True` la
  búsqueda es la de siempre. Para desactivar una fuente: poner su flag en `False`; deja de consultarse (búsqueda y
  enlace pegado), la página la muestra «en pausa por decisión» y cada búsqueda lo deja en sus avisos. Mientras estén
  encendidos, la página advierte «LinkedIn activo pese a robots.txt» / «Chumi activo pese a sus Condiciones de Uso».
  Decisión de Sofia (12-11-2026): ambas quedan activas; detalle en `PRODUCT.md`, «Decisiones de riesgo aceptado».
  Sin cambios de esquema ni de datos.
- **A vigilar:** si LinkedIn empieza a responder 429 seguido (una petición extra por oferta), bajar
  `RESULTADOS_POR_BUSQUEDA` o `TERMINOS_LINKEDIN`.

## Pendientes

## Pendientes
- **Token de autenticación local (A3):** La API local exige ahora un token (`JT_TOKEN`) en el header `X-JT-Token`. Configúralo en `.env` (o consulta el token generado al arrancar en `docker logs`).
- **SSRF en `/api/aviso` (A2):** Solo acepta portales de empleo conocidos (allowlist de dominios + validación de IPs privadas).
- **Docker no-root (M2):** El contenedor corre como usuario `jt` (UID 1000). Requiere migrar permisos de los volúmenes existentes.

- **«informático junior» (activo desde 14-10):** criterio de salida: si en unas 10 corridas no llega ninguna oferta
  útil con el motivo «rol: informático junior», se quita el término. Detalle en el historial.
- **Diagnóstico de términos (15-10):** el plan de tres fases (contadores, retiros de términos y ubicaciones, términos
  nuevos) tiene la primera fase aprobada y las otras dos sin decidir. Detalle en el historial.
- **Falso positivo «Desarrollador de Negocios» → «rol: desarrollo»:** se revisa solo si el patrón se repite.
- **Avisos reales del sistema (notificaciones del navegador):** no se han probado con el navegador real; el flujo se
  probó simulado.
- **Pregunta abierta:** «Ofertas 0» con «2 relevantes nuevas» en la página (ya pasaba antes del despliegue de avisos).
- **Papelera de OneDrive:** los originales borrados el 14-10 siguen en la nube hasta que Sofia la vacíe a mano.
- **Base local en OneDrive:** `ofertas.db` en la carpeta del proyecto está dentro de OneDrive. Sin decisión aún.





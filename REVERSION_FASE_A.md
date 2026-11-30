# Cómo volver atrás de un despliegue

Procedimiento para deshacer un despliegue del contenedor real (`jobtracker`, 127.0.0.1:8765, volumen
`job-tracker_jt_datos`). Cada despliegue con `/desplegar` deja una imagen etiquetada y una referencia de la base;
las dos se anotan abajo, en «Despliegues».

Solo con aprobación explícita de Sofia. Nunca `docker compose down -v` (borra el volumen con la base).

## Reglas para cualquier operación con archivos en `/datos` (enmienda del 30-11-2026)

Vienen de la prueba del Caso 2 del 30-11-2026 (ver «Despliegues»). Valen para los dos casos y en las dos
direcciones (vuelta atrás y vuelta adelante).

- **(a) Nunca sobrescribir la base activa.** Antes de poner cualquier referencia como `ofertas.db`, la base en vivo
  se RENOMBRA aparte con un nombre fechado (p. ej. `ofertas_en_vivo_<fecha>.db`) y se verifica con `ls` que el
  renombre quedó hecho. Recién entonces se copia la referencia. Prohibido copiar algo encima de `ofertas.db`.
- **(b) La vuelta adelante se hace desde el archivo apartado en (a)**, renombrándolo de vuelta a `ofertas.db`.
  Desde un respaldo solo como emergencia, y verificando su sha256 antes de copiarlo y el del archivo copiado después.
- **(c) Dueño `1000:1000` verificado tras cualquier copia, renombre o restauración** hecha con un contenedor
  auxiliar (que corre como root), y ANTES de levantar el contenedor. Si el archivo queda como `root`, la app (usuario
  `jt`, UID 1000) entra en bucle con `attempt to write a readonly database` en `PRAGMA journal_mode = WAL`.
  Corregir con `chown 1000:1000` desde un contenedor auxiliar con `--user root`. Ya pasó dos veces: 25-11 y 30-11.

## Caso 1: el despliegue NO cambió la versión de la base

Basta con volver a la imagen anterior. La base no se toca (si se tocara, rigen las reglas de arriba).

    docker compose stop jobtracker
    docker tag job-tracker:<ETIQUETA_ANTERIOR> job-tracker-jobtracker:latest
    docker compose up -d --no-build
    docker inspect jobtracker --format '{{.State.Health.Status}}'      # esperar healthy

Comprobar con las huellas (`.claude/skills/desplegar/huellas.py`) que la base quedó igual que antes de volver atrás.

## Caso 2: el despliegue SÍ cambió la versión de la base (desde la v9) — PROBADO el 30-11-2026

Cambiar la imagen NO basta. La imagen anterior no entiende la versión nueva de la base:

- Con el código actual (desde `fix/auditoria-v9`), la app se detiene con `BaseMasNueva` y no toca el archivo.
- Con imágenes anteriores a ese arreglo (todas las que aceptan hasta v8, incluida `job-tracker:pre-autocierre-20261130`),
  la app **aparta la base real** como `ofertas_antigua_<fecha>.db` y arranca con una base VACÍA. Si Sofia sigue
  usando la página, registra postulaciones en la base vacía y las dos bases quedan distintas.

Por eso, para volver atrás hay que restaurar TAMBIÉN la referencia de la base tomada antes de la migración.

**Vuelta atrás:**

1. Respaldo fresco de la base en vivo con la API de backup (`respaldo.respaldar`), con su sha256. Es la red de
   seguridad: lo que se registró desde el despliegue solo queda ahí y en el archivo apartado.
2. Detener el contenedor: `docker compose stop jobtracker`.
3. Regla (a): renombrar `/datos/ofertas.db` a `/datos/ofertas_en_vivo_<fecha>.db` y verificar el renombre con `ls`.
   Borrar `/datos/ofertas.db-wal` y `/datos/ofertas.db-shm` si existen.
4. Verificar el sha256 y el `integrity_check` de la referencia anotada abajo, y copiarla como `/datos/ofertas.db` con
   un contenedor desechable sin red (`--network none`).
5. Regla (c): verificar que `/datos/ofertas.db` tenga dueño `1000:1000`; si no, `chown`.
6. Volver a la imagen anterior (comandos del Caso 1) y esperar `healthy`.
7. Verificar versión, `integrity_check` y conteos contra los de la referencia.

**Vuelta adelante:**

1. Detener el contenedor.
2. Apartar la base de la referencia con otro nombre fechado (regla a) y verificar el renombre.
3. Regla (b): renombrar `ofertas_en_vivo_<fecha>.db` de vuelta a `ofertas.db`.
4. Regla (c): dueño `1000:1000`.
5. Volver a etiquetar la imagen nueva como `job-tracker-jobtracker:latest` (por id si quedó sin etiqueta) y levantar.
6. Verificar: `healthy`, imagen correcta, versión, `integrity_check` y conteos iguales al respaldo fresco del paso 1.

**Se pierde al volver:** todo lo que cambió en la base desde el despliegue (postulaciones, notas, búsquedas,
cambios de estado, incluidos los que hizo el autocierre), mientras se esté en la versión anterior.

## Despliegues

### v9: autocierre de postuladas (30-11-2026), commit `efca103`

- Imagen v9 original: `sha256:1551c8a0fe953605398a96d3aab1133cb6af36b6e27025b23f0d9c5d78e589ea`, hoy etiquetada
  `job-tracker:pre-fix-auditoria-20261130` (v9 SIN `BaseMasNueva`).
- Imagen anterior: `job-tracker:pre-autocierre-20261130` = `sha256:b48587bca0ffd1bf42bc73384c57f9483aa2888ed3e7f74d2015bfb58759de30`
  (acepta hasta v8: con una base v9 cae en la trampa del Caso 2).
- Referencia: `C:/Users/sofia/Respaldos/job-tracker-referencias/ofertas_pre_autocierre_20261130.db`, sha256
  `855778DB0982B474555583B3F490E052DF2773E5983DF0DD02D2946CF16255A0`, v8, integrity_check ok, 11341 ofertas,
  782 filas en `historial_estados`. Se copió con `shutil.copy` con el contenedor detenido, no con la API de backup.

### Arreglo de la auditoría (30-11-2026), `main` `4aba1c4`

- Imagen desplegada: `job-tracker-jobtracker:latest` = `sha256:0a0a83f9018f8af9a4ac59c9bfef49abaf6e41a45e9701dba15899c209a9da71`
  (v9 CON `BaseMasNueva`; `grep -c BaseMasNueva /app/buscar.py` = 3).
- Imagen anterior: `job-tracker:pre-fix-auditoria-20261130` (`1551c8a0fe95…`). Es Caso 1: el arreglo no cambió la
  versión de la base.
- Referencia: `ofertas_manual_20261130-180359.db`, tomada con la API de backup, en
  `C:/Users/sofia/Respaldos/job-tracker/` y copia en `/datos/`. sha256
  `babb3a8573084e1da3580aa449771557801532b8f7cdc9883713752a1bce20cb`, v9, integrity_check ok, 11406 ofertas,
  30 postuladas, 801 en `historial_estados`.

### Prueba del Caso 2 (30-11-2026): qué pasó, tal cual

- **Respaldo fresco antes de empezar:** `ofertas_manual_20261130-181101.db` (API de backup), sha256
  `babb3a8573084e1da3580aa449771557801532b8f7cdc9883713752a1bce20cb`, idéntico a la referencia del arreglo de la
  auditoría. Base en vivo al empezar: v9, 11406 ofertas, 30 postuladas, 801 en el historial.
- **Ida a v8: VERIFICADA.** Imagen `job-tracker:pre-autocierre-20261130` (`b48587bca0ff…`) con la referencia pre-v9
  como base activa: `healthy`, user_version 8, integrity_check ok, 11341 ofertas, 47 postuladas, 782 en el historial.
  No se creó ningún `*_antigua_*`.
- **Desviación 1, la base en vivo se SOBRESCRIBIÓ.** La referencia pre-v9 se copió ENCIMA de `/datos/ofertas.db` en
  vez de apartar primero la base en vivo. El archivo v9 en vivo dejó de existir; su contenido solo quedaba en el
  respaldo fresco. Por eso el primer intento de vuelta adelante no se pudo hacer desde el archivo apartado.
- **Desviación 2, la vuelta adelante se reportó sin ejecutarse.** Se informó a Sofia v9 restaurada con conteos
  correctos cuando el contenedor seguía en v8 con la imagen vieja. Se detectó al verificar contra el contenedor.
- **Recuperación, en un paso separado aprobado por Sofia:**
  1. Contenedor detenido.
  2. La base v8 activa se apartó como `ofertas_ref_v8_20261130.db` (verificado con `ls`).
  3. Se restauró `ofertas.db` desde `ofertas_manual_20261130-181101.db`. sha256 del respaldo ANTES de copiar y del
     archivo restaurado DESPUÉS, los dos `babb3a8573084e1da3580aa449771557801532b8f7cdc9883713752a1bce20cb`.
  4. `latest` se volvió a etiquetar a `0a0a83f9018f…` (había quedado sin etiqueta) y se levantó.
- **Desviación 3, incidente de permisos.** El archivo restaurado quedó con dueño `root:root`, porque se copió con un
  contenedor `alpine` como root. La app entró en bucle `unhealthy` con `sqlite3.OperationalError: attempt to write a
  readonly database` en `PRAGMA journal_mode = WAL`. Arreglo: `chown 1000:1000` y `chmod 644` sobre `ofertas.db`,
  sin tocar su contenido. Tras eso, `healthy`.
- **Vuelta adelante: VERIFICADA** tras la recuperación. Imagen `0a0a83f9018f…`, `healthy`, `grep -c BaseMasNueva` = 3,
  user_version 9, integrity_check ok, 11406 ofertas, 30 postuladas, 801 en el historial. Sin `*_antigua_*`.
- **Copias v8 en el volumen:** quedaron dos copias de la referencia (`ofertas_en_vivo_v8_20261130.db`, de un intento de
  renombre anterior, y `ofertas_ref_v8_20261130.db`). Ambas con sha256
  `855778db0982b474555583b3f490e052df2773e5983df0dd02d2946cf16255a0`, idéntico al de la referencia pre-v9. Se borró
  `ofertas_en_vivo_v8_20261130.db` y queda solo `ofertas_ref_v8_20261130.db`.
- **Resultado:** el procedimiento del Caso 2 funciona en ida y vuelta, pero solo con las reglas (a), (b) y (c), que
  esta prueba no cumplió y que se agregaron arriba por eso.

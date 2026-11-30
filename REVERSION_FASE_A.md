# Cómo volver atrás de un despliegue

Procedimiento para deshacer un despliegue del contenedor real (`jobtracker`, 127.0.0.1:8765, volumen
`job-tracker_jt_datos`). Cada despliegue con `/desplegar` deja una imagen etiquetada y una referencia de la base;
las dos se anotan abajo, en «Despliegues».

Solo con aprobación explícita de Sofia. Nunca `docker compose down -v` (borra el volumen con la base).

## Caso 1: el despliegue NO cambió la versión de la base

Basta con volver a la imagen anterior. La base no se toca.

    docker compose stop jobtracker
    docker tag job-tracker:<ETIQUETA_ANTERIOR> job-tracker-jobtracker:latest
    docker compose up -d --no-build
    docker inspect jobtracker --format '{{.State.Health.Status}}'      # esperar healthy

Comprobar con las huellas (`.claude/skills/desplegar/huellas.py`) que la base quedó igual que antes de volver atrás.

## Caso 2: el despliegue SÍ cambió la versión de la base (desde la v9)

Cambiar la imagen NO basta. La imagen anterior no entiende la versión nueva de la base:

- Con el código actual (desde `fix/auditoria-v9`), la app se detiene con `BaseMasNueva` y no toca el archivo.
- Con imágenes anteriores a ese arreglo (todas las que aceptan hasta v8, incluida `job-tracker:pre-autocierre-20261130`),
  la app **aparta la base real** como `ofertas_antigua_<fecha>.db` y arranca con una base VACÍA. Si Sofia sigue
  usando la página, registra postulaciones en la base vacía y las dos bases quedan distintas.

Por eso, para volver atrás hay que restaurar TAMBIÉN la referencia de la base tomada antes de la migración:

1. Detener el contenedor: `docker compose stop jobtracker`.
2. Respaldar la base actual (la de la versión nueva) con la API de backup, fuera del volumen, con su sha256. Lo que
   se registró desde el despliegue solo queda en ese respaldo: hay que pasarlo a mano si se quiere conservar.
3. Verificar el sha256 y el `integrity_check` de la referencia anotada abajo.
4. Copiar la referencia sobre `/datos/ofertas.db` del volumen, con un contenedor desechable sin red
   (`--network none`), y borrar `/datos/ofertas.db-wal` y `/datos/ofertas.db-shm` si existen.
5. Volver a la imagen anterior (comandos del Caso 1) y esperar `healthy`.
6. Huellas: la base debe ser idéntica a la referencia (misma versión, conteos y sha256 por tabla).

Probar estos pasos sobre una COPIA en un volumen temporal (puerto 8767) antes de hacerlo sobre la base real.

**Se pierde al volver:** todo lo que cambió en la base desde el despliegue (postulaciones, notas, búsquedas,
cambios de estado, incluidos los que hizo el autocierre).

## Despliegues

### v9: autocierre de postuladas (30-11-2026), commit `efca103`

- Imagen desplegada: `job-tracker-jobtracker:latest` = `sha256:1551c8a0fe953605398a96d3aab1133cb6af36b6e27025b23f0d9c5d78e589ea`.
- Imagen anterior: `job-tracker:pre-autocierre-20261130` = `sha256:b48587bca0ffd1bf42bc73384c57f9483aa2888ed3e7f74d2015bfb58759de30`
  (acepta hasta v8: con una base v9 cae en la trampa del Caso 2).
- Referencia: `C:/Users/sofia/Respaldos/job-tracker-referencias/ofertas_pre_autocierre_20261130.db`, sha256
  `855778DB0982B474555583B3F490E052DF2773E5983DF0DD02D2946CF16255A0` (verificado el 30-11-2026), v8, integrity_check ok,
  11341 ofertas, 782 filas en `historial_estados`.
- Ojo: esta referencia se copió con `shutil.copy` con el contenedor detenido, no con la API de backup, y no hay
  copia en el volumen. No sigue el paso 3 de `/desplegar`.
- Tipo: Caso 2 (la base pasó de v8 a v9 y el autocierre cerró 16 postulaciones el 30-11).
- **Reversión NO probada todavía.**

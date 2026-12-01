#!/usr/bin/env bash
# Aplica esquema y datos de prueba a las bases del bloque de la agencia.
# Idempotente: el seed hace TRUNCATE antes de insertar.
source "$(dirname "$0")/lib.sh"
require_env
INICIALIZAR=0
[ "${1:-}" = "--inicializar" ] && INICIALIZAR=1
CARGAR_DATOS=1

[ -z "$(dc ps -q agencia-db 2>/dev/null)" ] && { echo "[seed] agencia-db no esta levantada. Ejecuta: make agencia-up"; exit 1; }

# Regla 11: seed.sql hace TRUNCATE del catalogo. Si la agencia ya tiene datos
# —inventario ajustado a mano, alias añadidos— esto se los lleva por delante, y
# "recargar los datos de prueba" no suena a operacion destructiva hasta que lo es.
# Solo se respalda si HAY algo que perder: en una instalacion nueva sobra.

aplicar() {  # $1 = base, $2 = usuario, $3... = ficheros
  local db="$1" user="$2"; shift 2
  for f in "$@"; do
    [ -f "$f" ] || { echo "[seed] falta $f"; return 1; }
    printf '[seed] %-12s <- %s\n' "$db" "$f"
    dc exec -T agencia-db psql -v ON_ERROR_STOP=1 -q -U "$user" -d "$db" < "$f" || return 1
  done
}

aplicar "$(env_get CAT_DB_NAME)"   "$(env_get CAT_DB_USER)" \
        services/catalogo/schema.sql \
  || { echo "[seed] FALLO al cargar el catalogo"; exit 1; }
EXISTENTES="$(dc exec -T agencia-db psql -v ON_ERROR_STOP=1 -tAq -U "$(env_get CAT_DB_USER)" -d "$(env_get CAT_DB_NAME)" \
  -c "SELECT (SELECT count(*) FROM catalogo_item) + (SELECT count(*) FROM existencias) + (SELECT count(*) FROM item_alias)")" || exit 1
if [ "$EXISTENTES" != "0" ]; then
  if [ "$INICIALIZAR" = "1" ]; then
    CARGAR_DATOS=0
    echo "[seed] catálogo existente: se conserva; solo se aplican esquemas."
  else
    echo "[seed] la agencia YA tiene datos y el seed hace TRUNCATE: respaldando antes…"
    bash scripts/backup.sh >/dev/null || {
      echo "[seed] el respaldo fallo. No se continua (regla 11 de docs/PLAN.md)."; exit 1; }
    echo "[seed] respaldo hecho."
  fi
fi

if [ "$CARGAR_DATOS" = "1" ]; then
  aplicar "$(env_get CAT_DB_NAME)" "$(env_get CAT_DB_USER)" services/catalogo/seed.sql || exit 1
fi

if [ -f services/appointments/schema.sql ]; then
  aplicar "$(env_get CITAS_DB_NAME)" "$(env_get CITAS_DB_USER)" \
          services/appointments/schema.sql services/appointments/seed.sql \
    || { echo "[seed] FALLO al cargar citas"; exit 1; }
fi

if [ -f services/policies/schema.sql ]; then
  aplicar "$(env_get POL_DB_NAME)" "$(env_get POL_DB_USER)" services/policies/schema.sql \
    || { echo "[seed] FALLO al cargar politicas"; exit 1; }
fi

# Auditoria del panel: la misma tabla en cada base que el panel escribe.
for par in "$(env_get CAT_DB_NAME):$(env_get CAT_DB_USER)" \
           "$(env_get CITAS_DB_NAME):$(env_get CITAS_DB_USER)"; do
  aplicar "${par%%:*}" "${par##*:}" services/admin/schema.sql \
    || { echo "[seed] FALLO al crear admin_log en ${par%%:*}"; exit 1; }
done

# Identidad del panel: usuarios, sesiones e intentos. Solo en la base de citas.
aplicar "$(env_get CITAS_DB_NAME)" "$(env_get CITAS_DB_USER)" \
        services/admin/schema-usuarios.sql \
  || { echo "[seed] FALLO al crear las tablas de usuarios"; exit 1; }

echo "[seed] catalogo cargado:"
dc exec -T agencia-db psql -U "$(env_get CAT_DB_USER)" -d "$(env_get CAT_DB_NAME)" \
  -c "SELECT categoria, nombre, unidades_libres FROM disponibilidad_item WHERE categoria='Polo' ORDER BY nombre"

#!/usr/bin/env bash
# Aplica esquema y datos de prueba a las bases del bloque de la agencia.
# Idempotente: el seed hace TRUNCATE antes de insertar.
source "$(dirname "$0")/lib.sh"
require_env

[ -z "$(dc ps -q agencia-db 2>/dev/null)" ] && { echo "[seed] agencia-db no esta levantada. Ejecuta: make agencia-up"; exit 1; }

aplicar() {  # $1 = base, $2 = usuario, $3... = ficheros
  local db="$1" user="$2"; shift 2
  for f in "$@"; do
    [ -f "$f" ] || { echo "[seed] falta $f"; return 1; }
    printf '[seed] %-12s <- %s\n' "$db" "$f"
    dc exec -T agencia-db psql -v ON_ERROR_STOP=1 -q -U "$user" -d "$db" < "$f" || return 1
  done
}

aplicar "$(env_get CAT_DB_NAME)"   "$(env_get CAT_DB_USER)" \
        services/catalogo/schema.sql services/catalogo/seed.sql \
  || { echo "[seed] FALLO al cargar el catalogo"; exit 1; }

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

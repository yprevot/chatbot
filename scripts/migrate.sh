#!/usr/bin/env bash
# Aplica services/postgres/schema.sql a un stack YA levantado.
#
#   bash scripts/migrate.sh
#
# initdb solo corre cuando el volumen esta vacio, asi que sin esto los volumenes
# existentes se quedan sin las tablas y vistas nuevas. El DDL es idempotente:
# ejecutarlo dos veces seguidas no rompe nada (regla 8 del plan).
source "$(dirname "$0")/lib.sh"
require_env

DB="$(env_get CHATBOT_DB_NAME || echo chatbot)"
USER="$(env_get CHATBOT_DB_USER || echo chatbot)"

if [ -z "$(dc ps -q postgres 2>/dev/null)" ]; then
  echo "[migrate] postgres no esta levantado. Ejecuta: make up"; exit 1
fi

echo "[migrate] aplicando schema.sql sobre '${DB}'…"
RO_PW="$(env_get CHAT_RO_PASSWORD || echo cambiar-esto)"

# Se aplica como SUPERUSUARIO: el esquema crea un rol (chat_ro) y otorga permisos,
# y eso el dueño de la base no puede hacerlo. La contraseña entra como ajuste de
# sesion para que no viaje dentro del fichero, que si esta en el repositorio.
if dc exec -T postgres psql -v ON_ERROR_STOP=1 -U "$(env_get POSTGRES_USER)" -d "$DB" \
     -v ro_password="$RO_PW" -v app_user="$USER" -f - -f /schema/schema.sql <<'SQL'
SELECT set_config('app.chat_ro_password', :'ro_password', false) IS NOT NULL;
SELECT set_config('app.chatbot_user', :'app_user', false) IS NOT NULL;
SQL
then
  echo "[migrate] OK"
else
  echo "[migrate] FALLO al aplicar el esquema"; exit 1
fi

# La contraseña se fija siempre, no solo al crear el rol: rotarla en .env y volver
# a migrar tiene que bastar.
dc exec -T postgres psql -v ON_ERROR_STOP=1 -q -U "$(env_get POSTGRES_USER)" -d "$DB" \
  -v ro_password="$RO_PW" -f - >/dev/null <<'SQL'
SELECT format('ALTER ROLE chat_ro WITH PASSWORD %L', :'ro_password') \gexec
SQL
[ $? -eq 0 ] || exit 1

echo "[migrate] objetos en '${DB}':"
dc exec -T postgres psql -U "$USER" -d "$DB" -c "\dt" -c "\dv"

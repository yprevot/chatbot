#!/bin/bash
# Crea las tres bases del stack y el esquema de memoria del chat.
# Solo se ejecuta en el PRIMER arranque de un volumen vacio. Es idempotente.
set -euo pipefail

psql_super() { psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" "$@"; }

create_role_and_db() {
  local db="$1" user="$2" pass="$3"
  echo "[initdb] asegurando rol '$user' y base '$db'"
  psql_super <<-EOSQL
	DO \$\$
	BEGIN
	  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '${user}') THEN
	    CREATE ROLE ${user} LOGIN PASSWORD '${pass}';
	  ELSE
	    ALTER ROLE ${user} WITH LOGIN PASSWORD '${pass}';
	  END IF;
	END
	\$\$;
	EOSQL

  if ! psql_super -tAc "SELECT 1 FROM pg_database WHERE datname='${db}'" | grep -q 1; then
    psql_super -c "CREATE DATABASE ${db} OWNER ${user};"
  else
    psql_super -c "ALTER DATABASE ${db} OWNER TO ${user};"
  fi

  psql_super -c "GRANT ALL PRIVILEGES ON DATABASE ${db} TO ${user};"
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "${db}" \
    -c "GRANT ALL ON SCHEMA public TO ${user};"
}

create_role_and_db "${LITELLM_DB_NAME}" "${LITELLM_DB_USER}" "${LITELLM_DB_PASSWORD}"
create_role_and_db "${CHATBOT_DB_NAME}" "${CHATBOT_DB_USER}" "${CHATBOT_DB_PASSWORD}"

echo "[initdb] aplicando esquema del chat en '${CHATBOT_DB_NAME}'"
# El DDL vive en services/postgres/schema.sql (montado en /schema) para no tenerlo
# duplicado entre initdb y scripts/migrate.sh. Sin --host: durante initdb el servidor
# escucha solo en el socket Unix y una conexion TCP a 127.0.0.1 seria rechazada.
psql -v ON_ERROR_STOP=1 \
  --username "${POSTGRES_USER}" --dbname "${CHATBOT_DB_NAME}" \
  -v ro_password="${CHAT_RO_PASSWORD}" -v app_user="${CHATBOT_DB_USER}" \
  -f - -f /schema/schema.sql <<'SQL'
SELECT set_config('app.chat_ro_password', :'ro_password', false) IS NOT NULL;
SELECT set_config('app.chatbot_user', :'app_user', false) IS NOT NULL;
SQL

echo "[initdb] listo"

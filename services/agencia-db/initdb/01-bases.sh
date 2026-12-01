#!/bin/bash
# Crea las tres bases del bloque de la agencia, una por dominio, cada una con su
# propio rol. NINGUN rol puede leer la base de otro dominio: es justo lo que se
# quiere poner a prueba en este bloque (ver docs/PLAN.md, Fases 13-16).
set -euo pipefail

crear() {
  local db="$1" user="$2" pass="$3" ext="${4:-}"
  echo "[agencia-db] base '$db' y rol '$user'"
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-SQL
	DO \$\$
	BEGIN
	  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '${user}') THEN
	    CREATE ROLE ${user} LOGIN PASSWORD '${pass}';
	  ELSE
	    ALTER ROLE ${user} WITH LOGIN PASSWORD '${pass}';
	  END IF;
	END
	\$\$;
	SQL

  if ! psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
       -tAc "SELECT 1 FROM pg_database WHERE datname='${db}'" | grep -q 1; then
    psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
      -c "CREATE DATABASE ${db} OWNER ${user};"
  fi

  # Revocar el acceso publico: sin esto, cualquier rol podria conectarse.
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
    -c "REVOKE ALL ON DATABASE ${db} FROM PUBLIC;" \
    -c "GRANT ALL PRIVILEGES ON DATABASE ${db} TO ${user};"

  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "${db}" \
    -c "GRANT ALL ON SCHEMA public TO ${user};"

  # Las extensiones las instala el superusuario; el rol del dominio no puede.
  for e in $ext; do
    psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "${db}" \
      -c "CREATE EXTENSION IF NOT EXISTS ${e};"
    echo "[agencia-db]   extension ${e} en ${db}"
  done
}

# unaccent + pg_trgm: desambiguacion de nombres de modelo (Taos/Tiguan/Touareg)
crear "${CAT_DB_NAME}"  "${CAT_DB_USER}"  "${CAT_DB_PASSWORD}"  "unaccent pg_trgm fuzzystrmatch"
# btree_gist: restriccion de exclusion que impide el doble-booking
crear "${CITAS_DB_NAME}" "${CITAS_DB_USER}" "${CITAS_DB_PASSWORD}" "btree_gist"
# vector: busqueda semantica de politicas
crear "${POL_DB_NAME}"  "${POL_DB_USER}"  "${POL_DB_PASSWORD}"  "vector"

# Agenda de PRUEBAS: misma forma que la real, datos aparte. El banco de pruebas
# agenda citas de verdad; sin una base propia acaban mezcladas con las del
# personal. Rol distinto para que la separacion no dependa de la buena voluntad
# del codigo de prueba, sino de que no tiene la credencial.
crear "${CITAS_TEST_DB_NAME:-citas_test}" "${CITAS_TEST_DB_USER:-citas_test}" \
      "${CITAS_TEST_DB_PASSWORD:-cambiar-esto}" "btree_gist"

echo "[agencia-db] listo"

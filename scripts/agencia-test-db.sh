#!/usr/bin/env bash
# Prepara la AGENDA DE PRUEBAS: base, rol y esquema propios para el banco de tests.
#
#   bash scripts/agencia-test-db.sh
#
# Por que existe: `test_agencia.py` agenda citas de verdad contra el servicio real.
# Durante meses fueron a parar a la agenda que el personal mira cada mañana
# ("Cliente 3", "Idem Test"...). La solucion no es acordarse de limpiar —una prueba
# que falla a mitad no limpia—, sino que las pruebas no tengan forma de escribir
# ahi: base distinta, rol distinto, credencial distinta.
#
# Es idempotente y barato (unos pocos psql), asi que `make test` lo invoca siempre:
# initdb solo corre con el volumen vacio y un stack ya existente se quedaria sin
# esta base sin enterarse.
source "$(dirname "$0")/lib.sh"
require_env

SU="$(env_get AGENCIA_DB_USER)"
DB="$(env_get CITAS_TEST_DB_NAME || echo citas_test)"
USER="$(env_get CITAS_TEST_DB_USER || echo citas_test)"
PW="$(env_get CITAS_TEST_DB_PASSWORD || echo cambiar-esto)"

if [ -z "$(dc ps -q agencia-db 2>/dev/null)" ]; then
  echo "[test-db] agencia-db no esta levantada. Ejecuta: make agencia-up"; exit 1
fi

psu() { dc exec -T agencia-db psql -v ON_ERROR_STOP=1 -q -U "$SU" "$@"; }

# El rol se (re)ajusta siempre, no solo al crearlo: rotar la clave en .env y
# volver a ejecutar esto tiene que bastar.
psu -d "$SU" <<SQL
DO \$\$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '${USER}') THEN
    CREATE ROLE ${USER} LOGIN PASSWORD '${PW}';
  ELSE
    ALTER ROLE ${USER} WITH LOGIN PASSWORD '${PW}';
  END IF;
END
\$\$;
SQL

if ! psu -d "$SU" -tAc "SELECT 1 FROM pg_database WHERE datname='${DB}'" | grep -q 1; then
  echo "[test-db] creando la base '${DB}'"
  psu -d "$SU" -c "CREATE DATABASE ${DB} OWNER ${USER};"
fi

psu -d "$SU" -c "REVOKE ALL ON DATABASE ${DB} FROM PUBLIC;" \
             -c "GRANT ALL PRIVILEGES ON DATABASE ${DB} TO ${USER};"
psu -d "$DB" -c "GRANT ALL ON SCHEMA public TO ${USER};"
# btree_gist la instala el superusuario: sostiene la restriccion de exclusion que
# impide el doble-booking, y sin ella el esquema no se aplica.
psu -d "$DB" -c "CREATE EXTENSION IF NOT EXISTS btree_gist;"

# ── Catalogo de pruebas ─────────────────────────────────────────────────────
# Para poder cargar un vertical distinto (barberia) sin tocar el inventario real:
# seed-barberia.sql empieza con TRUNCATE, y la regla 11 prohibe que eso caiga
# sobre datos de verdad.
CAT_DB="$(env_get CAT_TEST_DB_NAME || echo inventario_test)"
CAT_USER="$(env_get CAT_TEST_DB_USER || echo inv_test)"
CAT_PW="$(env_get CAT_TEST_DB_PASSWORD || echo cambiar-esto)"

psu -d "$SU" <<SQL
DO \$\$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '${CAT_USER}') THEN
    CREATE ROLE ${CAT_USER} LOGIN PASSWORD '${CAT_PW}';
  ELSE
    ALTER ROLE ${CAT_USER} WITH LOGIN PASSWORD '${CAT_PW}';
  END IF;
END
\$\$;
SQL

if ! psu -d "$SU" -tAc "SELECT 1 FROM pg_database WHERE datname='${CAT_DB}'" | grep -q 1; then
  echo "[test-db] creando la base '${CAT_DB}'"
  psu -d "$SU" -c "CREATE DATABASE ${CAT_DB} OWNER ${CAT_USER};"
fi
psu -d "$SU" -c "REVOKE ALL ON DATABASE ${CAT_DB} FROM PUBLIC;" \
             -c "GRANT ALL PRIVILEGES ON DATABASE ${CAT_DB} TO ${CAT_USER};"
psu -d "$CAT_DB" -c "GRANT ALL ON SCHEMA public TO ${CAT_USER};"
for e in unaccent pg_trgm fuzzystrmatch; do
  psu -d "$CAT_DB" -c "CREATE EXTENSION IF NOT EXISTS ${e};"
done
for f in services/catalogo/schema.sql services/catalogo/seed-barberia.sql; do
  [ -f "$f" ] || continue
  printf '[test-db] %-16s <- %s\n' "$CAT_DB" "$f"
  dc exec -T agencia-db psql -v ON_ERROR_STOP=1 -q -U "$CAT_USER" -d "$CAT_DB" < "$f" \
    || { echo "[test-db] FALLO al aplicar $f"; exit 1; }
done

# Mismo esquema y mismo seed que la agenda real: si la de pruebas se comporta
# distinto, las pruebas dejan de decir nada sobre la de verdad.
for f in services/appointments/schema.sql services/appointments/seed.sql; do
  [ -f "$f" ] || continue
  printf '[test-db] %-12s <- %s\n' "$DB" "$f"
  dc exec -T agencia-db psql -v ON_ERROR_STOP=1 -q -U "$USER" -d "$DB" < "$f" \
    || { echo "[test-db] FALLO al aplicar $f"; exit 1; }
done

echo "[test-db] '${DB}' lista ($(dc exec -T agencia-db psql -tAU "$USER" -d "$DB" \
      -c 'SELECT count(*) FROM citas' 2>/dev/null | tr -d '[:space:]') citas)"

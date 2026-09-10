#!/usr/bin/env bash
# Respalda las dos bases del stack: la del chat y la de la agencia.
#
#   bash scripts/backup.sh
#
# Los .gz quedan en 0600: llevan TODAS las conversaciones y los datos personales
# de las citas (ver docs/SECURITY.md, S6).
source "$(dirname "$0")/lib.sh"
require_env
mkdir -p backups
STAMP="$(date +%Y%m%d-%H%M)"

echo "[backup] volcando Postgres (chat)…"
dc exec -T postgres pg_dumpall -U "$(env_get POSTGRES_USER)" \
  | gzip > "backups/${STAMP}-chat.sql.gz"
echo "[backup] -> backups/${STAMP}-chat.sql.gz ($(du -h "backups/${STAMP}-chat.sql.gz" | cut -f1))"

if [ -n "$(dc ps -q agencia-db 2>/dev/null)" ]; then
  echo "[backup] volcando Postgres (agencia)…"
  dc exec -T agencia-db pg_dumpall -U "$(env_get AGENCIA_DB_USER)" \
    | gzip > "backups/${STAMP}-agencia.sql.gz"
  echo "[backup] -> backups/${STAMP}-agencia.sql.gz ($(du -h "backups/${STAMP}-agencia.sql.gz" | cut -f1))"
else
  echo "[backup] agencia-db no esta levantada; se omite"
fi

chmod 600 backups/*.gz 2>/dev/null || true
echo "[backup] listo. Guarda tambien tu .env por separado: sin sus contraseñas"
echo "         estos volcados no se pueden restaurar."

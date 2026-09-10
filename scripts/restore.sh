#!/usr/bin/env bash
# Restaura el ultimo respaldo (o el que se indique).
#
#   bash scripts/restore.sh
#   RESTORE_CHAT=backups/2026...-chat.sql.gz bash scripts/restore.sh
#
# DESTRUCTIVO: sobrescribe el contenido actual de las bases.
source "$(dirname "$0")/lib.sh"
require_env

CHAT="${RESTORE_CHAT:-$(ls -1t backups/*-chat.sql.gz 2>/dev/null | head -1)}"
AGENCIA="${RESTORE_AGENCIA:-$(ls -1t backups/*-agencia.sql.gz 2>/dev/null | head -1)}"

[ -n "$CHAT" ] || { echo "[restore] no hay respaldo del chat en backups/"; exit 1; }

echo "[restore] ATENCION: se va a sobrescribir el contenido de las bases."
printf '[restore] restaurar %s ? [escribe SI] ' "$CHAT"
read -r r; [ "$r" = "SI" ] || { echo "[restore] cancelado"; exit 1; }

echo "[restore] chat <- $CHAT"
gunzip -c "$CHAT" | dc exec -T postgres psql -U "$(env_get POSTGRES_USER)" -d postgres

if [ -n "$AGENCIA" ] && [ -n "$(dc ps -q agencia-db 2>/dev/null)" ]; then
  echo "[restore] agencia <- $AGENCIA"
  gunzip -c "$AGENCIA" | dc exec -T agencia-db psql -U "$(env_get AGENCIA_DB_USER)" -d postgres
fi

echo "[restore] listo. Comprueba con: make smoke"

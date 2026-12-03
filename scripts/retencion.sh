#!/usr/bin/env bash
# Purga explícita por dominio; --simular no escribe ni genera respaldos.
source "$(dirname "$0")/lib.sh"
require_env
set -e
SIMULAR=0
[ "${1:-}" = "--simular" ] && SIMULAR=1
BACKED_UP=0
TOTAL=0

purge() {
  local svc="$1" db="$2" role="$3" table="$4" column="$5" days="$6" extra="${7:-true}" n
  case "$days" in ''|*[!0-9]*) echo "[retencion] plazo inválido para $table"; exit 1;; esac
  [ "$days" != "0" ] || { info "$db.$table: retención desactivada"; return; }
  local where="$column < now() - interval '$days days' AND ($extra)"
  n="$(dc exec -T "$svc" psql -v ON_ERROR_STOP=1 -tAq -U "$role" -d "$db" \
      -c "SELECT count(*) FROM $table WHERE $where")"
  if [ "$SIMULAR" = "1" ]; then
    info "$db.$table: se borrarían $n filas (más de $days días)"
  elif [ "$n" != "0" ]; then
    if [ "$BACKED_UP" = "0" ]; then
      bash scripts/backup.sh || exit 1
      BACKED_UP=1
    fi
    dc exec -T "$svc" psql -v ON_ERROR_STOP=1 -q -U "$role" -d "$db" \
      -c "DELETE FROM $table WHERE $where" >/dev/null
    TOTAL=$((TOTAL+n))
    ok "$db.$table: borradas $n filas"
  else
    ok "$db.$table: nada que borrar"
  fi
}

DB="$(env_get CHATBOT_DB_NAME)"; ROLE="$(env_get CHATBOT_DB_USER)"
D_MSG="$(env_get RETENCION_MENSAJES_DIAS || echo 90)"
purge postgres "$DB" "$ROLE" chat_messages created_at "$D_MSG"
MENSAJES_RESTANTES="m.session_id=conversaciones.session_id"
if [ "$SIMULAR" = "1" ]; then
  case "$D_MSG" in ''|*[!0-9]*) echo '[retencion] plazo inválido'; exit 1;; esac
  MENSAJES_RESTANTES="$MENSAJES_RESTANTES AND m.created_at >= now() - interval '$D_MSG days'"
fi
purge postgres "$DB" "$ROLE" conversaciones ultima_at "$D_MSG" \
  "NOT EXISTS (SELECT 1 FROM chat_messages m WHERE $MENSAJES_RESTANTES)"
purge postgres "$DB" "$ROLE" chat_errors created_at "$(env_get RETENCION_ERRORES_DIAS || echo 30)"
purge postgres "$DB" "$ROLE" tool_calls created_at "$(env_get RETENCION_TOOLCALLS_DIAS || echo 180)"
purge postgres "$DB" "$ROLE" chat_leads created_at "$(env_get RETENCION_LEADS_DIAS || echo "$D_MSG")"

if [ -n "$(dc ps -q agencia-db)" ]; then
  CITAS_DB="$(env_get CITAS_DB_NAME)"; CITAS_ROLE="$(env_get CITAS_DB_USER)"
  D_AUDIT="$(env_get RETENCION_AUDITORIA_DIAS || echo 180)"
  purge agencia-db "$CITAS_DB" "$CITAS_ROLE" citas fin "$(env_get RETENCION_CITAS_DIAS || echo 180)"
  purge agencia-db "$CITAS_DB" "$CITAS_ROLE" admin_log created_at "$D_AUDIT"
  purge agencia-db "$(env_get CAT_DB_NAME)" "$(env_get CAT_DB_USER)" admin_log created_at "$D_AUDIT"
  purge agencia-db "$CITAS_DB" "$CITAS_ROLE" intentos_login creado_at "$(env_get RETENCION_LOGIN_DIAS || echo 30)"
  purge agencia-db "$CITAS_DB" "$CITAS_ROLE" sesiones expira_at "$(env_get RETENCION_LOGIN_DIAS || echo 30)"
fi
[ "$SIMULAR" = "1" ] && echo '[retencion] simulación: no se borró nada.' || echo "[retencion] $TOTAL filas eliminadas; copia previa conservada."

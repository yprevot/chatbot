#!/usr/bin/env bash
# Borra lo que ya no hay derecho a conservar. S-c de docs/PENDIENTE.md.
#
#   bash scripts/retencion.sh            # aplica la retencion de .env
#   bash scripts/retencion.sh --simular  # dice que borraria, sin borrar
#
# chat_messages crecia para siempre, y no guarda solo texto: guarda lo que
# escriben los clientes, con sus correos y telefonos dentro. "Lo guardamos todo
# por si acaso" no es una politica de datos, es la ausencia de una.
#
# Las tres tablas tienen plazos distintos a proposito:
#   · chat_messages  — es el dato personal. Plazo corto.
#   · chat_errors    — diagnostico. Util unas semanas, no un año.
#   · tool_calls     — telemetria sin texto libre del usuario. Aguanta mas.
#
# Para los verticales sanitarios (Fase 23) esto no es una mejora: es requisito, y
# el plazo baja a semanas. Se cambia en .env, no aqui.
source "$(dirname "$0")/lib.sh"
require_env

SIMULAR=0
[ "${1:-}" = "--simular" ] && SIMULAR=1

DB="$(env_get CHATBOT_DB_NAME || echo chatbot)"
USER="$(env_get CHATBOT_DB_USER || echo chatbot)"
D_MSG="$(env_get RETENCION_MENSAJES_DIAS || echo 90)"
D_ERR="$(env_get RETENCION_ERRORES_DIAS  || echo 30)"
D_TOOL="$(env_get RETENCION_TOOLCALLS_DIAS || echo 180)"

[ -n "$(dc ps -q postgres 2>/dev/null)" ] || { echo "[retencion] postgres no esta levantado"; exit 1; }

psqlc() { dc exec -T postgres psql -v ON_ERROR_STOP=1 -tAq -U "$USER" -d "$DB" -c "$1"; }

total=0
for par in "chat_messages:$D_MSG" "chat_errors:$D_ERR" "tool_calls:$D_TOOL"; do
  tabla="${par%%:*}"; dias="${par##*:}"

  # 0 = conservar indefinidamente. Es una opcion legitima, pero explicita.
  if [ "$dias" = "0" ]; then
    info "  $tabla: sin limite (retencion desactivada)"
    continue
  fi

  n="$(psqlc "SELECT count(*) FROM ${tabla} WHERE created_at < now() - interval '${dias} days'" 2>/dev/null || echo "?")"
  [ "$n" = "?" ] && { warn "  $tabla: no se pudo consultar"; continue; }

  if [ "$SIMULAR" = "1" ]; then
    info "  $tabla: se borrarian $n filas de mas de ${dias} dias"
  elif [ "$n" = "0" ]; then
    ok "$tabla: nada que borrar (limite ${dias} dias)"
  else
    psqlc "DELETE FROM ${tabla} WHERE created_at < now() - interval '${dias} days'" >/dev/null
    ok "$tabla: borradas $n filas de mas de ${dias} dias"
    total=$((total + n))
  fi
done

if [ "$SIMULAR" = "1" ]; then
  echo "[retencion] simulacion: no se ha borrado nada."
else
  echo "[retencion] $total filas eliminadas."
  # El espacio no se devuelve al sistema sin esto, y en una tabla que se purga
  # cada dia la diferencia se nota. No es VACUUM FULL: no bloquea.
  dc exec -T postgres psql -q -U "$USER" -d "$DB" \
     -c "VACUUM (ANALYZE) chat_messages, chat_errors, tool_calls" >/dev/null 2>&1 || true
fi

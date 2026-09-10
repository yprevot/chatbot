#!/usr/bin/env bash
# Consola de lectura sobre las conversaciones y los errores (Fase 12).
# Todo sale de la base 'chatbot'; no toca nada.
#
#   bash scripts/console.sh chats
#   bash scripts/console.sh chat   <session_id>
#   bash scripts/console.sh errors
#   bash scripts/console.sh trace  <request_id>
source "$(dirname "$0")/lib.sh"
require_env

DB="$(env_get CHATBOT_DB_NAME || echo chatbot)"
USER="$(env_get CHATBOT_DB_USER || echo chatbot)"

q() { dc exec -T postgres psql -U "$USER" -d "$DB" "$@"; }

case "${1:-}" in

  chats)
    head_ "Ultimas 20 conversaciones"
    q -c "SELECT session_id,
                 messages,
                 model,
                 to_char(last_at, 'DD/MM HH24:MI') AS ultimo,
                 left(coalesce(last_url,''), 40)   AS url
          FROM chat_sessions
          ORDER BY last_at DESC
          LIMIT 20"
    ;;

  chat)
    sid="${2:-}"
    [ -n "$sid" ] || { echo "Uso: $0 chat <session_id>   (lista con: $0 chats)"; exit 1; }
    head_ "Conversacion $sid"
    # -v + :'sid' : lo entrecomilla psql. Interpolar el valor en el SQL a mano
    # dejaba la puerta abierta a inyeccion desde el nombre de sesion.
    q -v sid="$sid" -P pager=off -c "SELECT to_char(created_at,'HH24:MI:SS') AS hora,
                              role,
                              content,
                              coalesce(latency_ms::text,'') AS ms
                       FROM chat_trace
                       WHERE session_id = :'sid'
                       ORDER BY created_at, id"
    ;;

  errors)
    head_ "Ultimos 20 errores"
    q -c "SELECT to_char(created_at,'DD/MM HH24:MI') AS cuando,
                 stage, http_status AS status,
                 coalesce(session_id,'-')  AS sesion,
                 coalesce(request_id,'-')  AS request,
                 error
          FROM chat_recent_errors
          LIMIT 20"
    ;;

  trace)
    rid="${2:-}"
    [ -n "$rid" ] || { echo "Uso: $0 trace <request_id>   (sale del log de nginx: make logs)"; exit 1; }
    head_ "Traza de la peticion $rid"
    q -v rid="$rid" -x -c "SELECT role, content, model, prompt_tokens, completion_tokens,
                    latency_ms, finish_reason, ip, url,
                    error_stage, error_status, error_message
             FROM chat_trace
             WHERE request_id = :'rid'
             ORDER BY created_at, id"
    ;;

  *)
    echo "Uso: $0 [chats | chat <session_id> | errors | trace <request_id>]"
    exit 1
    ;;
esac

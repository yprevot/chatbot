#!/usr/bin/env bash
# Crea (o rota) una clave virtual de LiteLLM POR SERVICIO. S-b de PENDIENTE.md.
#
#   bash scripts/gateway-keys.sh          # crea las que falten
#   bash scripts/gateway-keys.sh --rotar  # descarta las actuales y emite nuevas
#
# Hasta ahora los tres servicios que hablan con el gateway compartian la
# LITELLM_MASTER_KEY. Eso significa: sin control de gasto por servicio, sin poder
# revocar uno sin romper los otros, y cualquiera de ellos podia pedir cualquier
# modelo. La master key es ademas la credencial de ADMINISTRACION del gateway:
# quien la tenga puede emitir claves, ver el gasto y borrar configuracion.
#
# Cada clave lleva su lista de modelos y su presupuesto. Con modelos locales el
# gasto es 0 y el presupuesto no llega a morder; el dia que se pase a nube, si.
#
# 'policies' necesita chat-fast ademas de los embeddings desde que hay reranking
# (C-e): un juez lee pregunta y fragmento y dice si responde. Sigue sin poder
# pedir chat-default ni chat-smart, que es lo que se queria acotar.
source "$(dirname "$0")/lib.sh"
require_env

MK="$(env_get LITELLM_MASTER_KEY)"
LL="http://127.0.0.1:$(env_get LITELLM_PORT || echo 4000)"
ROTAR=0
[ "${1:-}" = "--rotar" ] && ROTAR=1

curl -sf --max-time 10 "$LL/health/liveliness" -H "Authorization: Bearer $MK" >/dev/null \
  || { echo "[keys] el gateway no responde en $LL. Ejecuta: make up"; exit 1; }

# alias | variable de .env | modelos permitidos | presupuesto USD | rpm
#
# El orquestador necesita los alias del contrato Y los locales: los fallbacks de
# config.*.yaml desvian a local-qwen, y si la clave no lo permite el fallback
# falla justo cuando mas falta hace.
SERVICIOS="
orchestrator|LITELLM_KEY_ORCHESTRATOR|chat-default,chat-fast,chat-smart,local-qwen,local-small,local-minicpm|${GW_BUDGET_ORCHESTRATOR:-25}|120
policies|LITELLM_KEY_POLICIES|embed-default,chat-default,chat-fast,local-qwen,local-small|${GW_BUDGET_POLICIES:-5}|240
tester|LITELLM_KEY_TESTER|chat-default,chat-fast,chat-smart,local-qwen,local-small,embed-default|${GW_BUDGET_TESTER:-5}|240
"

emitir() {
  local alias="$1" modelos="$2" budget="$3" rpm="$4"
  local lista
  lista="$(printf '%s' "$modelos" | awk -F, '{for(i=1;i<=NF;i++) printf "%s\"%s\"", (i>1?",":""), $i}')"
  curl -sf --max-time 20 -X POST "$LL/key/generate" \
    -H "Authorization: Bearer $MK" -H "Content-Type: application/json" \
    -d "{\"key_alias\":\"${alias}\",\"models\":[${lista}],
         \"max_budget\":${budget},\"budget_duration\":\"30d\",\"rpm_limit\":${rpm},
         \"metadata\":{\"servicio\":\"${alias}\",\"emitida_por\":\"gateway-keys.sh\"}}" \
    | python3 -c 'import sys,json; print(json.load(sys.stdin)["key"])' 2>/dev/null
}

borrar() {
  curl -sf --max-time 20 -X POST "$LL/key/delete" \
    -H "Authorization: Bearer $MK" -H "Content-Type: application/json" \
    -d "{\"key_aliases\":[\"$1\"]}" >/dev/null 2>&1 || true
}

COPIADO=0
# Los servicios llegan por el descriptor 3, no por stdin: ningun comando de
# dentro del bucle (backup.sh, curl...) puede ya tragarse los que faltan.
while IFS='|' read -r -u 3 alias var modelos budget rpm; do
  [ -n "${alias:-}" ] || continue
  actual="$(env_get "$var" 2>/dev/null || true)"

  if [ -n "$actual" ] && [ "$ROTAR" = "0" ]; then
    # ¿Sigue siendo valida? Una clave en .env que el gateway ya no reconoce
    # —base recreada, por ejemplo— es peor que no tenerla: falla en caliente.
    if curl -sf --max-time 10 "$LL/v1/models" -H "Authorization: Bearer $actual" >/dev/null 2>&1; then
      ok "$alias ya tiene clave valida"
      continue
    fi
    warn "$alias tenia una clave que el gateway ya no reconoce; se reemite"
  fi

  if [ "$COPIADO" = "0" ]; then
    cp -p "$ENV_FILE" "${ENV_FILE}.bak-keys-$(date +%Y%m%d-%H%M%S)-$$" || exit 1
    # </dev/null: sin esto el respaldo hereda el stdin del bucle (el heredoc)
    # y se traga los servicios restantes: cada pasada emitía una sola clave.
    bash scripts/backup.sh >/dev/null </dev/null || exit 1
    COPIADO=1
  fi
  borrar "$alias"
  nueva="$(emitir "$alias" "$modelos" "$budget" "$rpm")"
  if [ -z "$nueva" ]; then
    bad "no se pudo emitir la clave de $alias"; exit 1
  fi
  env_set "$var" "$nueva" || exit 1
  ok "$alias -> $var  (modelos: $modelos · tope ${budget}\$/30d · ${rpm} rpm)"
done 3<<EOF
$SERVICIOS
EOF

echo
echo "[keys] AHORA hay que recrear los servicios para que la recojan:"
echo "       docker compose --env-file .env up -d --force-recreate orchestrator policies"

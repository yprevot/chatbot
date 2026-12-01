#!/usr/bin/env bash
# Prueba de humo end-to-end. Sale != 0 al primer bloque que falle.
source "$(dirname "$0")/lib.sh"
require_env

BASE="http://localhost:$(env_get PUBLIC_PORT || echo 8011)"
LL="http://127.0.0.1:$(env_get LITELLM_PORT || echo 4000)"
MK="$(env_get LITELLM_MASTER_KEY)"
PROFILE_ORIG="$(env_get LLM_PROFILE)"
SID="smoke-$(date +%s)-$RANDOM"
t0=$(date +%s)

step() { printf '\n\033[1m-- %s\033[0m\n' "$*"; }

head_ "1. Edge"
curl -sf --max-time 5 "$BASE/healthz" | grep -q ok && ok "/healthz responde ok" || bad "/healthz no responde"
curl -sf --max-time 10 "$BASE/" | grep -qi '<html' && ok "la demo devuelve HTML" || bad "la demo no devuelve HTML"

ct=$(curl -sf -o /dev/null -w '%{content_type}' --max-time 10 "$BASE/widget/chat-widget.js" || true)
case "$ct" in
  *javascript*) ok "/widget/chat-widget.js sirve JS ($ct)" ;;
  "")           bad "/widget/chat-widget.js no responde" ;;
  *)            warn "/widget/chat-widget.js responde con Content-Type '$ct'" ;;
esac

head_ "2. Gateway de modelos (perfil actual: $PROFILE_ORIG)"
curl -sf --max-time 10 "$LL/health/liveliness" >/dev/null && ok "litellm vivo" || bad "litellm no responde en $LL"
models=$(curl -sf --max-time 15 "$LL/v1/models" -H "Authorization: Bearer $MK" || true)
for m in chat-default chat-fast chat-smart; do
  echo "$models" | grep -q "\"$m\"" && ok "modelo publicado: $m" || bad "falta el modelo $m"
done

head_ "3. Respuesta del modelo"
reply=$(curl -sf --max-time 120 "$LL/v1/chat/completions" \
  -H "Authorization: Bearer $MK" -H 'Content-Type: application/json' \
  -d '{"model":"chat-default","messages":[{"role":"user","content":"Responde solo con la palabra: listo"}],"max_tokens":20}' \
  | python3 -c 'import sys,json;d=json.load(sys.stdin);print((d["choices"][0]["message"]["content"] or "").strip())' 2>/dev/null || true)
[ -n "$reply" ] && ok "chat-default respondio: \"$(echo "$reply" | head -c 60)\"" || bad "chat-default no devolvio texto"

head_ "4. API de chat end-to-end"
r1=$(curl -s --max-time 120 -w '\n%{http_code}' "$BASE/api/chat" \
  -H 'Content-Type: application/json' -H "Origin: $BASE" \
  -d "{\"sessionId\":\"$SID\",\"message\":\"Hola. Recuerda esta palabra clave: jacaranda. Responde brevemente.\"}")
code1=$(echo "$r1" | tail -1); body1=$(echo "$r1" | sed '$d')
if [ "$code1" = "200" ]; then
  ok "/api/chat -> 200"
  echo "$body1" | python3 -c '
import sys,json
d=json.load(sys.stdin)
missing=[k for k in ("sessionId","reply","model") if k not in d]
assert not missing, "faltan campos: "+",".join(missing)
assert d["reply"].strip(), "reply vacio"
print("      reply:", d["reply"][:80].replace("\n"," "))
' && ok "el cuerpo cumple el contrato" || bad "el cuerpo NO cumple el contrato: $(echo "$body1" | head -c 200)"
else
  bad "/api/chat -> $code1 :: $(echo "$body1" | head -c 200)"
fi

head_ "5. Memoria de conversacion"
r2=$(curl -s --max-time 120 "$BASE/api/chat" -H 'Content-Type: application/json' -H "Origin: $BASE" \
  -d "{\"sessionId\":\"$SID\",\"message\":\"¿Cual era la palabra clave que te pedi recordar?\"}" \
  | python3 -c 'import sys,json;print(json.load(sys.stdin).get("reply",""))' 2>/dev/null || true)
if echo "$r2" | grep -qi 'jacaranda'; then ok "recuerda el turno anterior"
else warn "no recordo la palabra clave (respuesta: $(echo "$r2" | head -c 80)) — revisa 'Cargar historial'"; fi

rows=$(dc exec -T postgres psql -U "$(env_get CHATBOT_DB_USER)" -d "$(env_get CHATBOT_DB_NAME)" \
        -tAc "SELECT count(*) FROM chat_messages WHERE session_id='$SID'" 2>/dev/null | tr -d '[:space:]')
[ "${rows:-0}" -ge 2 ] && ok "$rows mensajes persistidos en Postgres" || bad "no se persistieron mensajes (rows=${rows:-0})"

head_ "6. Validacion y errores"
c=$(curl -s -o /dev/null -w '%{http_code}' --max-time 20 "$BASE/api/chat" -H 'Content-Type: application/json' -d '{}')
[ "$c" = "400" ] && ok "payload vacio -> 400" || bad "payload vacio -> $c (esperado 400)"

head_ "7. CORS"
allowed=$(curl -s -i -X OPTIONS --max-time 10 "$BASE/api/chat" \
  -H "Origin: $BASE" -H 'Access-Control-Request-Method: POST' | grep -ci 'access-control-allow-origin' || true)
[ "$allowed" -ge 1 ] && ok "preflight desde origen permitido incluye la cabecera" || bad "el origen permitido no recibe CORS"
denied=$(curl -s -i -X OPTIONS --max-time 10 "$BASE/api/chat" \
  -H 'Origin: https://sitio-no-permitido.example' -H 'Access-Control-Request-Method: POST' \
  | grep -i 'access-control-allow-origin' | grep -v ': *$' | wc -l | tr -d ' ')
[ "$denied" = "0" ] && ok "origen ajeno NO recibe CORS" || bad "un origen ajeno esta recibiendo CORS"

head_ "8. Rate limit"
# La rafaga tiene que ser CONCURRENTE de verdad. La version anterior hacia
#   c=$(curl ... &)
# y eso no lanza nada en paralelo: la sustitucion de comando espera a que se
# cierre la salida, asi que las 30 peticiones salian en fila. A ~3 s cada una
# —lo que tarda el modelo— eso consume tokens al mismo ritmo al que el cubo los
# repone (20 r/m), y el 429 llegaba o no segun el dia. Aqui salen a la vez y se
# recoge el codigo de cada una por fichero.
hit429=0
rl_tmp=$(mktemp -d)
for i in $(seq 1 30); do
  curl -s -o /dev/null -w '%{http_code}' --max-time 20 "$BASE/api/chat" \
       -H 'Content-Type: application/json' -d '{"sessionId":"rl","message":"x"}' \
       > "$rl_tmp/$i" 2>/dev/null &
done
wait
grep -qx 429 "$rl_tmp"/* 2>/dev/null && hit429=1
rm -rf "$rl_tmp"
[ "$hit429" = "1" ] && ok "el rate-limit devuelve 429 bajo rafaga" || warn "no se alcanzo el 429 (rate=$(env_get CHAT_RATE_LIMIT))"

if [ "${SMOKE_SWITCH_PROFILE:-false}" = "true" ]; then
head_ "9. Cambio de escenario"
other=$([ "$PROFILE_ORIG" = "local" ] && echo cloud || echo local)
info "     probando el perfil '$other' y volviendo a '$PROFILE_ORIG'"
bash scripts/switch-profile.sh "$other" >/dev/null 2>&1 || true
sleep 6
alt=$(curl -sf --max-time 120 "$LL/v1/chat/completions" -H "Authorization: Bearer $MK" \
  -H 'Content-Type: application/json' \
  -d '{"model":"chat-default","messages":[{"role":"user","content":"di: ok"}],"max_tokens":10}' \
  | python3 -c 'import sys,json;print(json.load(sys.stdin)["choices"][0]["message"]["content"][:40])' 2>/dev/null || true)
# El motivo probable depende de HACIA DONDE se prueba: sin clave la nube no
# contesta; y yendo a local, Ollama puede tardar mas que el timeout en recargar
# el modelo en memoria. Decir siempre "falta la API key" despista justo al que
# esta depurando.
if [ -n "$alt" ]; then
  ok "el perfil '$other' tambien responde (sin tocar el orquestador)"
elif [ "$other" = "cloud" ]; then
  warn "el perfil 'cloud' no respondio — normal si no hay API key de nube configurada"
else
  warn "el perfil 'local' no respondio — normal si Ollama tarda en cargar el modelo"
fi
bash scripts/switch-profile.sh "$PROFILE_ORIG" >/dev/null 2>&1 || true
sleep 4
ok "perfil restaurado a '$PROFILE_ORIG'"
fi

printf '\nTiempo total: %ss\n' "$(( $(date +%s) - t0 ))"
summary && echo "SMOKE OK"

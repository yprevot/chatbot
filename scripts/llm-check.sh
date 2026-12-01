#!/usr/bin/env bash
# ============================================================================
#  Sondea cada eslabon de las cadenas de proveedores, SIN cache.
#
#      make llm-check            (o: bash scripts/llm-check.sh)
#
#  Por cada eslabon (openai-default, openrouter-fast, local-qwen…) manda una
#  peticion minima directa —sin repliegue— y dice si contesta, en cuanto tiempo
#  y si la respuesta es utilizable. Despues prueba los tres alias de verdad: ahi
#  SI actua la cadena, y se ve si contesto el primer eslabon o uno de repliegue.
#
#  Usa la master key porque los nombres de eslabon no estan en las claves de los
#  servicios (solo los alias). Es la misma credencial que usa gateway-keys.sh.
#
#  Sin cache a proposito: la cache de LiteLLM (300 s) hace que una medida parezca
#  estable cuando es una sola muestra (CLAUDE.md, «Trampas conocidas»).
#
#  Gasta unos centimos si hay proveedores de pago en la cadena (max_tokens=64).
# ============================================================================
source "$(dirname "$0")/lib.sh"
require_env

MK="$(env_get LITELLM_MASTER_KEY)"
LL="http://127.0.0.1:$(env_get LITELLM_PORT || echo 4000)"

curl -sf --max-time 10 "$LL/health/liveliness" -H "Authorization: Bearer $MK" >/dev/null \
  || { echo "[llm-check] el gateway no responde en $LL. Ejecuta: make up"; exit 1; }

# Cadena actual y avisos (proveedores omitidos, politica de datos…)
head_ "Cadenas actuales"
python3 scripts/gen-llm-config.py --listar 2>&1 | sed 's/^/  /'
# El YAML en uso tiene que ser el de la cadena actual, o lo que se sondea no es lo que se configuro.
python3 scripts/gen-llm-config.py --comprobar -q 2>/dev/null \
  || warn "config.generated.yaml no coincide con el .env: ejecuta  make gen-llm  y recrea litellm"

sondear() {  # $1 = nombre de modelo, $2 = timeout (s)
  local nombre="$1" tmax="${2:-60}"
  MODELO="$nombre" TMAX="$tmax" LL="$LL" MK="$MK" python3 - <<'PY'
import json, os, re, sys, time, urllib.request, urllib.error
modelo, tmax = os.environ["MODELO"], float(os.environ["TMAX"])
cuerpo = json.dumps({"model": modelo, "max_tokens": 64, "temperature": 0,
                     "messages": [{"role": "user", "content": "Responde solo con la palabra: ok"}],
                     "cache": {"no-cache": True}}).encode()
req = urllib.request.Request(os.environ["LL"] + "/v1/chat/completions", data=cuerpo, method="POST",
                             headers={"Authorization": "Bearer " + os.environ["MK"],
                                      "Content-Type": "application/json"})
def limpiar(t):  # los proveedores devuelven la clave truncada en sus errores: fuera
    t = re.sub(r"(sk|or|AIza)[-_A-Za-z0-9*.]{6,}", "[clave]", str(t))
    return re.sub(r"\s+", " ", t)[:160]
t0 = time.monotonic()
try:
    with urllib.request.urlopen(req, timeout=tmax) as r:
        d = json.load(r)
        coste = r.headers.get("x-litellm-response-cost")
except urllib.error.HTTPError as e:
    try: msg = json.load(e).get("error", {}).get("message", "")
    except Exception: msg = ""
    print(f"FAIL|{time.monotonic()-t0:.1f}s|HTTP {e.code}: {limpiar(msg)}|")
    sys.exit(0)
except Exception as e:
    print(f"FAIL|{time.monotonic()-t0:.1f}s|{limpiar(type(e).__name__ + ': ' + str(e))}|")
    sys.exit(0)
seg = f"{time.monotonic()-t0:.1f}s"
msg = (d.get("choices") or [{}])[0].get("message") or {}
txt = (msg.get("content") or "").strip()
usado = d.get("model", "?")
tok = (d.get("usage") or {}).get("completion_tokens", "?")
extra = f"tokens={tok}" + (f" coste=${float(coste):.5f}" if coste else "")
if not txt:
    print(f"FAIL|{seg}|contenido VACIO ({extra}); un modelo de razonamiento sin desactivarlo hace esto|{usado}")
elif len(txt) > 120 or re.search(r"\b(the user|okay, |let me think)\b", txt, re.I):
    print(f"WARN|{seg}|respuesta larga o con razonamiento volcado: {limpiar(txt)[:60]}… ({extra})|{usado}")
else:
    print(f"OK|{seg}|{limpiar(txt)} ({extra})|{usado}")
PY
}

informar() {  # $1 = etiqueta, $2 = salida de sondear, $3 = modelo esperado (opcional)
  local etiqueta="$1" estado seg detalle usado
  IFS='|' read -r estado seg detalle usado <<<"$2"
  case "$estado" in
    OK)   ok   "$(printf '%-20s %6s  %s' "$etiqueta" "$seg" "$detalle")" ;;
    WARN) warn "$(printf '%-20s %6s  %s' "$etiqueta" "$seg" "$detalle")" ;;
    *)    bad  "$(printf '%-20s %6s  %s' "$etiqueta" "$seg" "$detalle")" ;;
  esac
  if [ -n "${3:-}" ] && [ -n "$usado" ] && [ "$usado" != "$3" ] && [ "$estado" != "FAIL" ]; then
    warn "$etiqueta: pidio $3 y contesto $usado  (REPLIEGUE: el primer eslabon fallo)"
  fi
}

head_ "Eslabones, uno a uno (sin repliegue)"
ESLABONES="$(python3 scripts/gen-llm-config.py --modelos 2>/dev/null)"
if [ -z "$ESLABONES" ]; then
  info "  (no hay eslabones de nube configurados: todo corre en local)"
fi
for m in $ESLABONES; do informar "$m" "$(sondear "$m" 60)"; done
informar "local-qwen"  "$(sondear local-qwen 120)"
informar "local-small" "$(sondear local-small 120)"

head_ "Alias, con la cadena entera (aqui SI hay repliegue)"
for a in chat-default chat-fast chat-smart; do
  informar "$a" "$(sondear "$a" 120)" "$a"
done

summary

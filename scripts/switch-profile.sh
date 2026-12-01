#!/usr/bin/env bash
# Cambia el escenario de inteligencia: local <-> cloud. Recrea SOLO litellm.
source "$(dirname "$0")/lib.sh"
require_env

target="${1:-}"
case "$target" in
  local|cloud) ;;
  *) echo "Uso: $0 [local|cloud]"; echo "Perfil actual: $(env_get LLM_PROFILE)"; exit 1 ;;
esac

current="$(env_get LLM_PROFILE)"
if [ "$current" = "$target" ]; then
  echo "[switch] ya estas en el perfil '$target'"
else
  # sed portable entre macOS (BSD) y Linux
  if sed --version >/dev/null 2>&1; then sed -i    "s/^LLM_PROFILE=.*/LLM_PROFILE=${target}/" .env
  else                                    sed -i '' "s/^LLM_PROFILE=.*/LLM_PROFILE=${target}/" .env; fi
  echo "[switch] LLM_PROFILE: ${current} -> ${target}"
fi

if [ "$target" = "cloud" ]; then
  for k in OPENROUTER_API_KEY ANTHROPIC_API_KEY GEMINI_API_KEY OPENAI_API_KEY; do
    v="$(env_get "$k")"; [ -n "$v" ] && { echo "[switch] clave presente: $k"; found=1; }
  done
  [ "${found:-0}" = "1" ] || echo "[switch] AVISO: no hay ninguna API key de nube en .env; el gateway caera al modelo local por fallback."
fi

echo "[switch] cadenas resueltas:"
python3 scripts/gen-llm-config.py --listar 2>&1 | sed 's/^/  /'

echo "[switch] recreando litellm…"
dc up -d --force-recreate litellm
wait_healthy litellm 120 || echo "[switch] AVISO: litellm aun no reporta healthy; revisa: docker compose logs litellm"
dc ps litellm
echo "[switch] listo. Verifica con: make llm-check && bash scripts/smoke-test.sh"

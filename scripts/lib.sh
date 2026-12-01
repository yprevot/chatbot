# Utilidades compartidas por los scripts. Se incluye con:  source scripts/lib.sh
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
ENV_FILE="${CHATBOT_ENV_FILE:-.env}"

C_OK=$'\033[32m'; C_BAD=$'\033[31m'; C_WARN=$'\033[33m'; C_DIM=$'\033[2m'; C_OFF=$'\033[0m'
PASS=0; FAIL=0; WARN=0

ok()   { printf '  %sPASS%s  %s\n' "$C_OK"   "$C_OFF" "$*"; PASS=$((PASS+1)); }
bad()  { printf '  %sFAIL%s  %s\n' "$C_BAD"  "$C_OFF" "$*"; FAIL=$((FAIL+1)); }
warn() { printf '  %sWARN%s  %s\n' "$C_WARN" "$C_OFF" "$*"; WARN=$((WARN+1)); }
info() { printf '%s%s%s\n' "$C_DIM" "$*" "$C_OFF"; }
head_() { printf '\n\033[1m== %s ==\033[0m\n' "$*"; }

# Lee UNA variable del .env sin sourcear el archivo entero.
# Descarta el comentario en linea (igual que hace Compose) y los espacios sobrantes,
# para que  OLLAMA_MODE=host   # host | container  devuelva exactamente "host".
env_get() {
  local k="$1" f="${2:-$ENV_FILE}" v
  [ -f "$f" ] || return 1
  v="$(sed -n "s/^${k}=//p" "$f" | head -1)"
  [ -n "$v" ] || return 1
  case "$v" in
    \"*|\'*) : ;;                       # valor entrecomillado: puede contener '#'
    *) v="${v%%[[:space:]]#*}" ;;       # comentario en linea: fuera
  esac
  v="${v%"${v##*[![:space:]]}"}"        # espacios finales
  v="${v#\"}"; v="${v%\"}"
  v="${v#\'}"; v="${v%\'}"
  printf '%s' "$v"
}

# Reescribe UNA variable del .env en su sitio (crea la linea si no existe).
# sed portable entre macOS (BSD) y Linux.
env_set() {
  local k="$1" v="$2" f="${3:-$ENV_FILE}"
  [ -f "$f" ] || return 1
  if grep -q "^${k}=" "$f"; then
    if sed --version >/dev/null 2>&1; then sed -i    "s|^${k}=.*|${k}=${v}|" "$f"
    else                                   sed -i '' "s|^${k}=.*|${k}=${v}|" "$f"; fi
  else
    printf '%s=%s\n' "$k" "$v" >> "$f"
  fi
}

require_env() {
  [ -f "$ENV_FILE" ] || { echo "ERROR: falta $ENV_FILE"; exit 1; }
}

# litellm monta services/litellm/config.generated.yaml, que sale del .env: tiene
# que estar al dia ANTES de cualquier up/restart (si no, arranca con la cadena
# de ayer). Un fallo del generador corta la operacion en vez de arrancar a medias.
dc() {
  case "${1:-}" in
    up|restart|create|run) python3 scripts/gen-llm-config.py -q --env "$ENV_FILE" || return 1 ;;
  esac
  docker compose --env-file "$ENV_FILE" "$@"
}

# Espera a que un servicio de compose quede healthy (o running si no tiene healthcheck)
wait_healthy() {
  local svc="$1" timeout="${2:-180}" t=0 st
  while [ "$t" -lt "$timeout" ]; do
    st="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' \
          "$(dc ps -q "$svc" 2>/dev/null)" 2>/dev/null || echo "missing")"
    case "$st" in
      healthy|running) return 0 ;;
      unhealthy)       sleep 3 ;;
      *)               sleep 3 ;;
    esac
    t=$((t+3))
    printf '.'
  done
  printf '\n'
  return 1
}

summary() {
  printf '\n\033[1mResumen:\033[0m %sPASS %d%s · %sWARN %d%s · %sFAIL %d%s\n' \
    "$C_OK" "$PASS" "$C_OFF" "$C_WARN" "$WARN" "$C_OFF" "$C_BAD" "$FAIL" "$C_OFF"
  [ "$FAIL" -eq 0 ]
}

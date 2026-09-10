#!/usr/bin/env bash
# Descarga en Ollama los modelos que usa el perfil local.
source "$(dirname "$0")/lib.sh"
require_env

MODE="$(env_get OLLAMA_MODE || echo host)"
MODELS="$(env_get OLLAMA_CHAT_MODEL) $(env_get OLLAMA_FAST_MODEL)"
EMBED="$(env_get OLLAMA_EMBED_MODEL)"
[ -n "$EMBED" ] && MODELS="$MODELS $EMBED"
# Alternativa local (alias 'local-minicpm'), si esta declarada. Es opcional a
# proposito: el chat no la usa por defecto y son 1,6 GB mas de descarga.
ALT="$(env_get OLLAMA_ALT_MODEL || true)"
[ -n "${ALT:-}" ] && MODELS="$MODELS $ALT"

pull() {
  if [ "$MODE" = "container" ]; then dc exec -T ollama ollama pull "$1"
  else ollama pull "$1"; fi
}
# 'ollama list' siempre muestra la etiqueta ( nomic-embed-text -> nomic-embed-text:latest ),
# asi que se normaliza el nombre antes de comparar; si no, se redescargaria en cada pasada.
have() {
  local want="$1"; case "$want" in *:*) ;; *) want="${want}:latest" ;; esac
  if [ "$MODE" = "container" ]; then dc exec -T ollama ollama list 2>/dev/null | awk 'NR>1{print $1}' | grep -qx "$want"
  else ollama list 2>/dev/null | awk 'NR>1{print $1}' | grep -qx "$want"; fi
}

for m in $MODELS; do
  [ -z "$m" ] && continue
  if have "$m"; then echo "[models] ya presente: $m"
  else echo "[models] descargando $m (puede tardar varios minutos)…"; pull "$m"; fi
done

echo "[models] inventario:"
if [ "$MODE" = "container" ]; then dc exec -T ollama ollama list; else ollama list; fi

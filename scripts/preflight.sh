#!/usr/bin/env bash
# Fase 0 — verifica que la maquina puede correr el stack. No modifica nada.
source "$(dirname "$0")/lib.sh"

head_ "Docker / OrbStack"
if command -v docker >/dev/null 2>&1; then
  if docker info >/dev/null 2>&1; then
    ok "docker responde (server $(docker version --format '{{.Server.Version}}' 2>/dev/null))"
    info "     contexto: $(docker context show 2>/dev/null)"
  else
    bad "docker esta instalado pero el daemon no responde — abre OrbStack"
  fi
else
  bad "docker no esta en el PATH — instala OrbStack (https://orbstack.dev)"
fi
docker compose version >/dev/null 2>&1 && ok "docker compose v2 disponible" || bad "falta 'docker compose' (plugin v2)"

head_ "Puertos"
PUBLIC_PORT="$(env_get PUBLIC_PORT || echo 8011)"
# Todos los puertos que el compose publica en el host. Se leen del .env para
# que el preflight no se quede atras cuando cambian (n8n y su 5678 ya no existen).
LITELLM_PORT="$(env_get LITELLM_PORT || echo 4000)"
ADMIN_PORT="$(env_get ADMIN_PORT || echo 9010)"
DOZZLE_PORT="$(env_get DOZZLE_PORT || echo 9999)"
TLS_PORT="$(env_get TLS_PORT || echo 8443)"
for p in "$PUBLIC_PORT" "$TLS_PORT" "$LITELLM_PORT" "$ADMIN_PORT" "$DOZZLE_PORT"; do
  holder="$(lsof -nP -iTCP:"$p" -sTCP:LISTEN 2>/dev/null | awk 'NR==2{print $1" (pid "$2")"}')"
  if [ -z "$holder" ]; then ok "puerto $p libre"
  else
    # Si lo ocupa nuestro propio stack, no es un problema
    if echo "$holder" | grep -qi 'docker\|orb'; then warn "puerto $p ocupado por $holder (probablemente este mismo stack)"
    else bad "puerto $p ocupado por $holder"; fi
  fi
done

head_ "Disco"
avail_gb=$(df -g / 2>/dev/null | awk 'NR==2{print $4}')
[ -z "$avail_gb" ] && avail_gb=$(df -BG / 2>/dev/null | awk 'NR==2{gsub("G","",$4);print $4}')
if [ "${avail_gb:-0}" -ge 30 ] 2>/dev/null; then ok "${avail_gb} GB libres"
else warn "solo ${avail_gb:-?} GB libres; los modelos de Ollama ocupan varios GB"; fi

head_ "Ollama"
OLLAMA_MODE="$(env_get OLLAMA_MODE || echo host)"
info "     OLLAMA_MODE=$OLLAMA_MODE"
if [ "$OLLAMA_MODE" = "host" ]; then
  if command -v ollama >/dev/null 2>&1; then ok "binario 'ollama' presente"
  else bad "falta ollama — instala con:  brew install ollama && brew services start ollama"; fi

  if curl -sf --max-time 5 http://localhost:11434/api/tags >/dev/null 2>&1; then
    ok "Ollama responde en localhost:11434"
  else
    bad "Ollama no responde en localhost:11434 — arranca con:  brew services start ollama"
  fi

  # EL punto que mas falla: Ollama solo escucha en 127.0.0.1 y los contenedores no llegan
  if docker info >/dev/null 2>&1; then
    if docker run --rm --add-host host.docker.internal:host-gateway curlimages/curl:8.10.1 \
         -sf --max-time 8 http://host.docker.internal:11434/api/tags >/dev/null 2>&1; then
      ok "los contenedores alcanzan Ollama en host.docker.internal:11434"
    else
      bad "los contenedores NO alcanzan Ollama. Ejecuta:
         launchctl setenv OLLAMA_HOST \"0.0.0.0:11434\"
         brew services restart ollama
       y vuelve a lanzar este preflight."
    fi
  fi
else
  ok "modo contenedor: Ollama lo levanta Docker (solo CPU en Apple Silicon)"
fi

head_ "Archivos del proyecto"
[ -f .env ] && ok ".env presente" || bad "falta .env — ejecuta: cp .env.example .env"
if [ -f .env ] && grep -q 'cambiar-esto' .env; then bad ".env todavia tiene secretos de ejemplo ('cambiar-esto')"; else
  [ -f .env ] && ok "secretos del .env personalizados"; fi
[ -f docker-compose.yml ] && ok "docker-compose.yml presente" || bad "falta docker-compose.yml"

summary && echo "PREFLIGHT OK"

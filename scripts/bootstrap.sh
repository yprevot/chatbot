#!/usr/bin/env bash
# ============================================================================
#  Arranque completo del stack, de cero a chat funcionando.
#  Deja TODA la salida en logs/bootstrap-report.txt para poder diagnosticar.
#
#      bash scripts/bootstrap.sh
#
#  Es idempotente: se puede volver a ejecutar tantas veces como haga falta.
# ============================================================================
cd "$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p logs
REPORT="logs/bootstrap-report.txt"
exec > >(tee "$REPORT") 2>&1

echo "=============================================================="
echo " BOOTSTRAP — $(date '+%Y-%m-%d %H:%M:%S %Z')"
echo " Host: $(uname -srm)  ·  Repo: $(pwd)"
echo "=============================================================="

source scripts/lib.sh

fatal() { echo; echo "XXX BOOTSTRAP DETENIDO: $*"; echo; echo "BOOTSTRAP FAILED"; exit 1; }

# ── 0. Requisitos minimos ───────────────────────────────────────────────────
head_ "0. Requisitos"
command -v docker >/dev/null 2>&1 || fatal "docker no esta en el PATH. Instala y abre OrbStack."
docker info >/dev/null 2>&1 || fatal "el daemon de Docker no responde. Abre OrbStack y reintenta."
docker compose version >/dev/null 2>&1 || fatal "falta el plugin 'docker compose' v2."
[ -f "$ENV_FILE" ] || fatal "falta .env (copia .env.example y personaliza los secretos)."
ok "docker $(docker version --format '{{.Server.Version}}') · contexto $(docker context show)"

# ── 1. Permisos de los bind mounts ──────────────────────────────────────────
# Los contenedores corren como usuarios sin privilegios y necesitan leer estos
# archivos. Sin esto, postgres/nginx fallan con "permission denied".
head_ "1. Permisos de archivos montados"
chmod -R a+rX services scripts 2>/dev/null || true
chmod a+x services/postgres/initdb/*.sh 2>/dev/null || true
ok "permisos de lectura asegurados en services/ y scripts/"

# ── 2. Artefactos derivados ─────────────────────────────────────────────────
head_ "2. Artefactos derivados"
bash scripts/gen-origins.sh || fatal "no se pudieron generar los orígenes"
# S-i: genera conf.d/tls.conf (vacio si TLS_ENABLED=false). Tiene que
# existir ANTES de levantar nginx: un bind mount a un fichero que no
# esta hace que Docker cree un directorio en su lugar.
bash scripts/gen-tls.sh || fatal "no se pudo generar TLS"
python3 scripts/gen-llm-config.py || fatal "no se pudo generar la configuracion de LiteLLM"
bash scripts/build-widget.sh || fatal "no se pudo generar el widget"

# ── 3. Validacion de la configuracion de Compose ────────────────────────────
head_ "3. Configuracion de Compose"
if dc config >/dev/null 2>&1; then ok "docker-compose.yml valido"
else dc config; fatal "docker-compose.yml no valida."; fi

# ── 4. Preflight (informativo, no bloquea salvo Docker) ─────────────────────
head_ "4. Preflight del entorno"
bash scripts/preflight.sh || warn "el preflight reporto problemas — sigue abajo el detalle"

# ── 5. Levantar el stack ────────────────────────────────────────────────────
head_ "5. Levantando el stack"
OLLAMA_MODE="$(env_get OLLAMA_MODE || echo host)"
if [ "$OLLAMA_MODE" = "container" ]; then
  info "     modo ollama-container (solo CPU en Apple Silicon)"
  docker compose --env-file "$ENV_FILE" -f docker-compose.yml -f docker-compose.ollama.yml \
    --profile ollama-container up -d || fatal "fallo 'docker compose up'"
else
  dc up -d || fatal "fallo 'docker compose up'"
fi

for svc in postgres redis litellm orchestrator demo-site nginx; do
  printf '  esperando %-10s' "$svc"
  if wait_healthy "$svc" 240; then echo " OK"; else
    echo " NO LLEGO A ESTADO SANO"
    echo "  ---- ultimos logs de $svc ----"
    dc logs --tail=40 "$svc" 2>&1 | sed 's/^/  | /'
    echo "  ------------------------------"
    FAIL=$((FAIL+1))
  fi
done

echo
dc ps

# ── 5b. Esquema de la base ──────────────────────────────────────────────────
# initdb solo corre con el volumen vacio; esto pone al dia los que ya existen.
head_ "5b. Esquema de 'chatbot'"
bash scripts/migrate.sh >/dev/null 2>&1 && ok "schema.sql aplicado (tablas y vistas al dia)" \
  || fatal "no se pudo aplicar schema.sql — revisa: bash scripts/migrate.sh"

# ── 6. Modelos de Ollama ────────────────────────────────────────────────────
head_ "6. Modelos"
if [ "$(env_get LLM_PROFILE)" = "local" ] || [ "$OLLAMA_MODE" = "container" ]; then
  bash scripts/pull-models.sh || warn "no se pudieron descargar los modelos de Ollama"
else
  info "     perfil cloud: se omite la descarga de modelos locales"
fi

# Las claves pertenecen al gateway, también en modo de conversación pura.
bash scripts/gateway-keys.sh || fatal "no se pudieron verificar las claves del gateway"
dc up -d --force-recreate orchestrator || fatal "no se pudo recrear el orquestador"
wait_healthy orchestrator 120 || fatal "el orquestador no está listo"

# ── 6b. Bloque de la agencia (perfil "agencia") ─────────────────────────────
head_ "6b. Bloque de la agencia"
if echo ",$(env_get COMPOSE_PROFILES)," | grep -q ',agencia,'; then
  bash scripts/agencia-seed.sh --inicializar >/dev/null 2>&1 && ok "esquemas listos; catálogo existente conservado" \
    || fatal "el esquema de agencia no terminó limpio — revisa: bash scripts/agencia-seed.sh --inicializar"
  dc up -d --force-recreate orchestrator policies admin || fatal "no se pudieron recrear los servicios"
  for svc in orchestrator policies admin; do
    wait_healthy "$svc" 120 || fatal "$svc no está listo después de inicializar"
  done
  if dc exec -T policies python -c "import urllib.request; urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:8092/ingesta',method='POST'),timeout=300)" >/dev/null 2>&1; then
    ok "politicas indexadas en el RAG"
  else
    # Es un FALLO, no un aviso: sin indice el bot contesta «no tengo esa
    # informacion» a todo lo de politicas y el bootstrap daba «OK» igualmente.
    bad "no se pudo indexar docs/politicas — revisa: make ingest-politicas"
  fi
else
  info "     perfil 'agencia' no activo: solo chat conversacional"
fi

# ── 7. Prueba de humo ───────────────────────────────────────────────────────
head_ "8. Prueba de humo"
if bash scripts/smoke-test.sh; then
  SMOKE=OK
else
  SMOKE=FALLO
fi

# ── 9. Resumen ──────────────────────────────────────────────────────────────
PUBLIC_PORT="$(env_get PUBLIC_PORT || echo 8011)"
echo
echo "=============================================================="
echo " RESULTADO: prueba de humo = $SMOKE"
echo "=============================================================="
echo " Demo + widget : http://localhost:${PUBLIC_PORT}/"
echo " API de chat   : POST http://localhost:${PUBLIC_PORT}/api/chat"
echo " Gateway LLM   : http://127.0.0.1:$(env_get LITELLM_PORT)/v1  (solo desde este Mac)"
echo " Escenario     : $(env_get LLM_PROFILE)   ·  cambiar con: make switch-cloud / make switch-local"
echo
echo " Reporte completo: $REPORT"
echo "=============================================================="
if [ "$SMOKE" = "OK" ] && [ "$FAIL" = "0" ]; then echo "BOOTSTRAP OK"; else echo "BOOTSTRAP CON FALLOS ($FAIL)"; fi

[ "$SMOKE" = "OK" ] && [ "$FAIL" = "0" ] || exit 1

#!/usr/bin/env bash
# ============================================================================
#  Cambia el giro de negocio del stack activo (conservando respaldo previo).
#
#      make giro                         # lista los giros disponibles y el actual
#      make giro ARGS=clinica            # Clínica Dental Sonrisa
#      make giro ARGS=restaurante        # Bistró La Terraza
#      make giro ARGS=agencia            # Agencia Volkswagen (por defecto)
#
#  Cumple la regla 1 (CLAUDE.md): los seeds hacen TRUNCATE del catalogo y se
#  reescribe .env, asi que respalda ambos ANTES de tocar nada.
# ============================================================================
source "$(dirname "$0")/lib.sh"
require_env

listar() {
  echo "Giros disponibles:"
  echo "  agencia      Agencia automotriz Volkswagen (por defecto; todas las pruebas)"
  echo "  clinica      Clínica Dental Sonrisa (servicios odontológicos, citas, seguros)"
  echo "  restaurante  Bistró La Terraza (carta por tiempos, alérgenos, reservaciones)"
  echo
  echo "Giro actual en .env:"
  echo "  BUSINESS_NAME : $(env_get BUSINESS_NAME || echo '(no definido)')"
  echo "  VOC_ITEM      : $(env_get VOC_ITEM || echo 'vehículo')"
  echo "  CORPUS_DIR    : $(env_get CORPUS_DIR || echo 'docs/politicas')"
}

GIRO="${1:-}"
case "$GIRO" in
  ""|--listar|-l)
    listar
    exit 0
    ;;
  agencia|clinica|restaurante)
    ;;
  *)
    echo "Uso: $0 [agencia|clinica|restaurante]" >&2
    listar >&2
    exit 1
    ;;
esac

[ -z "$(dc ps -q agencia-db 2>/dev/null)" ] && {
  echo "[giro] agencia-db no esta levantada. Ejecuta: make up" >&2
  exit 1
}

case "$GIRO" in
  agencia)
    SEED="services/catalogo/seed.sql"
    CORPUS="docs/politicas"
    VOC_ITEM="vehículo"
    VOC_ITEMS="vehículos"
    VOC_CATEGORIA="modelo"
    VOC_NOMBRE="versión"
    OCULTAR="true"
    NEGOCIO="la agencia"
    PROMPT="Eres el asistente de la agencia. Respondes dudas sobre vehículos disponibles, financiamiento, garantías y citas. Habla claro y en español."
    NOTAS=""
    ;;
  clinica)
    SEED="services/catalogo/seed-clinica.sql"
    CORPUS="docs/giros/clinica/politicas"
    VOC_ITEM="tratamiento"
    VOC_ITEMS="tratamientos"
    VOC_CATEGORIA="especialidad"
    VOC_NOMBRE="servicio"
    OCULTAR="false"
    NEGOCIO="Clínica Dental Sonrisa"
    PROMPT="Eres el asistente de Clínica Dental Sonrisa. Ayudas a los pacientes con tratamientos, precios orientativos, seguros dentales y citas. Habla claro, empático y en español."
    NOTAS="Las especialidades agrupan servicios clínicos. Si preguntan por dolor o emergencia, orienta hacia Consulta de urgencia."
    ;;
  restaurante)
    SEED="services/catalogo/seed-restaurante.sql"
    CORPUS="docs/giros/restaurante/politicas"
    VOC_ITEM="platillo"
    VOC_ITEMS="platillos"
    VOC_CATEGORIA="sección"
    VOC_NOMBRE="platillo"
    OCULTAR="false"
    NEGOCIO="Bistró La Terraza"
    PROMPT="Eres el anfitrión virtual de Bistró La Terraza. Ayudas a los comensales con la carta, alérgenos, horarios y reservaciones de mesa. Habla amable, breve y en español."
    NOTAS="Las categorías corresponden a los tiempos de la carta (Entradas, Platos fuertes, Postres, Bebidas). Las citas representan reservaciones de mesa."
    ;;
esac

[ -f "$SEED" ] || { echo "[giro] falta $SEED" >&2; exit 1; }
[ -d "$CORPUS" ] || { echo "[giro] falta el directorio $CORPUS" >&2; exit 1; }

# Regla 1: respaldar .env y bases ANTES de hacer TRUNCATE o sobrescribir config.
COPIA_ENV="${ENV_FILE}.bak-giro-$(date +%Y%m%d-%H%M%S)-$$"
cp -p "$ENV_FILE" "$COPIA_ENV" || exit 1
echo "[giro] respaldo de .env en $COPIA_ENV"
bash scripts/backup.sh >/dev/null </dev/null || {
  echo "[giro] el respaldo de bases fallo; se aborta sin tocar nada (regla 1)." >&2
  exit 1
}
echo "[giro] respaldo cifrado de bases listo."

echo "[giro] cargando catálogo de '$GIRO' ($SEED)…"
dc exec -T agencia-db psql -v ON_ERROR_STOP=1 -q \
  -U "$(env_get CAT_DB_USER)" -d "$(env_get CAT_DB_NAME)" < "$SEED" || exit 1

env_set VOC_ITEM           "$VOC_ITEM"
env_set VOC_ITEMS          "$VOC_ITEMS"
env_set VOC_CATEGORIA      "$VOC_CATEGORIA"
env_set VOC_NOMBRE         "$VOC_NOMBRE"
env_set OCULTAR_CONTEO     "$OCULTAR"
env_set CORPUS_DIR         "$CORPUS"
env_set BUSINESS_NAME      "\"$NEGOCIO\""
env_set CHAT_SYSTEM_PROMPT "\"$PROMPT\""
env_set CATALOGO_NOTAS     "\"$NOTAS\""
env_set TOOLS_ENABLED      "catalogo,citas,policies"

echo "[giro] recreando catalogo, orchestrator, policies y admin…"
dc up -d --force-recreate catalogo orchestrator policies admin || exit 1
for svc in catalogo orchestrator policies admin; do
  printf '  esperando %-13s' "$svc"
  wait_healthy "$svc" 120 && echo " OK" || { echo " FALLO"; exit 1; }
done

echo "[giro] indexando políticas de $CORPUS en el RAG…"
dc exec -T policies python -c "import urllib.request, json; r = urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:8092/ingesta', method='POST'), timeout=300); print('[giro] RAG:', json.load(r))" || exit 1

echo "[giro] listo: '$GIRO' ($NEGOCIO) activo en http://localhost:$(env_get PUBLIC_PORT || echo 8011)/"

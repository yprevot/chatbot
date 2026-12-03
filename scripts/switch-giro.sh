#!/usr/bin/env bash
# ============================================================================
#  Cambia el modelo/giro de negocio leyendo docs/giros/<nombre>/manifest.json.
#
#      make giro                         # descubre y lista los manifiestos disponibles
#      make giro ARGS=agencia            # Agencia Volkswagen (stock físico + citas, MXN)
#      make giro ARGS=clinica            # Clínica Dental Sonrisa (duración por servicio)
#      make giro ARGS=restaurante        # Bistró La Terraza (doble turno comida/cena)
#      make giro ARGS=saas               # Nébula Cloud CRM (USD, sin citas, URL + leads)
#
#  Añadir un negocio nuevo NO requiere editar este script: basta con crear
#  docs/giros/<mi-giro>/manifest.json + sus seeds y carpeta de políticas.
#
#  Cumple la regla 1 (CLAUDE.md): respalda .env y bases ANTES de tocar nada.
# ============================================================================
source "$(dirname "$0")/lib.sh"
require_env

GIROS_DIR="docs/giros"

listar() {
  ENV_FILE="$ENV_FILE" GIROS_DIR="$GIROS_DIR" python3 - <<'PY'
import json, os, pathlib
gdir = pathlib.Path(os.environ["GIROS_DIR"])
print("Modelos / giros declarativos disponibles (docs/giros/*/manifest.json):")
for mf in sorted(gdir.glob("*/manifest.json")):
    d = json.loads(mf.read_text(encoding="utf-8"))
    print(f"  {d['nombre']:13s} {d.get('descripcion', '')}")
PY
  echo
  echo "Configuración activa en $ENV_FILE:"
  echo "  BUSINESS_NAME : $(env_get BUSINESS_NAME || echo '(no definido)')"
  echo "  CURRENCY_CODE : $(env_get CURRENCY_CODE || echo 'MXN')"
  echo "  VOC_ITEM      : $(env_get VOC_ITEM || echo 'vehículo')"
  echo "  TOOLS_ENABLED : $(env_get TOOLS_ENABLED || echo '')"
  echo "  CTA_MODO      : $(env_get CATALOGO_CTA_MODO || echo 'cita')"
  echo "  CORPUS_DIR    : $(env_get CORPUS_DIR || echo 'docs/politicas')"
}

GIRO="${1:-}"
case "$GIRO" in
  ""|--listar|-l)
    listar
    exit 0
    ;;
esac

MANIFEST="$GIROS_DIR/$GIRO/manifest.json"
if [ ! -f "$MANIFEST" ]; then
  echo "[giro] no existe $MANIFEST" >&2
  echo >&2
  listar >&2
  exit 1
fi

[ -z "$(dc ps -q agencia-db 2>/dev/null)" ] && {
  echo "[giro] agencia-db no está levantada. Ejecuta: make up" >&2
  exit 1
}

# Validar ficheros referenciados por el manifiesto ANTES de respaldar o tocar nada.
eval "$(MANIFEST="$MANIFEST" python3 - <<'PY'
import json, os, pathlib, shlex, sys
m = json.loads(pathlib.Path(os.environ["MANIFEST"]).read_text(encoding="utf-8"))
seed_cat = m["seed_catalogo"]
seed_hor = m.get("seed_horarios") or ""
corpus   = m["corpus_dir"]
negocio  = m["business_name"]
if not pathlib.Path(seed_cat).is_file():
    sys.exit(f"echo '[giro] falta {seed_cat}' >&2; exit 1")
if seed_hor and not pathlib.Path(seed_hor).is_file():
    sys.exit(f"echo '[giro] falta {seed_hor}' >&2; exit 1")
if not pathlib.Path(corpus).is_dir():
    sys.exit(f"echo '[giro] falta directorio {corpus}' >&2; exit 1")
for k, v in [("SEED_CAT", seed_cat), ("SEED_HOR", seed_hor), ("CORPUS", corpus), ("NEGOCIO", negocio)]:
    print(f"{k}={shlex.quote(v)}")
PY
)" || exit 1

# Regla 1: respaldar .env y bases ANTES de hacer TRUNCATE o sobrescribir config.
COPIA_ENV="${ENV_FILE}.bak-giro-$(date +%Y%m%d-%H%M%S)-$$"
cp -p "$ENV_FILE" "$COPIA_ENV" || exit 1
echo "[giro] respaldo de .env en $COPIA_ENV"
bash scripts/backup.sh >/dev/null </dev/null || {
  echo "[giro] el respaldo de bases falló; se aborta sin tocar nada (regla 1)." >&2
  exit 1
}
echo "[giro] respaldo cifrado de bases listo."

echo "[giro] cargando catálogo de '$GIRO' ($SEED_CAT)…"
dc exec -T agencia-db psql -v ON_ERROR_STOP=1 -q \
  -U "$(env_get CAT_DB_USER)" -d "$(env_get CAT_DB_NAME)" < "$SEED_CAT" || exit 1

if [ -n "$SEED_HOR" ]; then
  echo "[giro] aplicando horarios de '$GIRO' ($SEED_HOR)…"
  dc exec -T agencia-db psql -v ON_ERROR_STOP=1 -q \
    -U "$(env_get CITAS_DB_USER)" -d "$(env_get CITAS_DB_NAME)" < "$SEED_HOR" || exit 1
fi

# Reescritura limpia y segura de las claves de negocio en .env desde el manifiesto.
ENV_FILE="$ENV_FILE" MANIFEST="$MANIFEST" python3 - <<'PY'
import json, os, pathlib

env_path = pathlib.Path(os.environ["ENV_FILE"])
m = json.loads(pathlib.Path(os.environ["MANIFEST"]).read_text(encoding="utf-8"))
voc = m["vocabulario"]
cta = m.get("cta") or {}

def fmt(val: str) -> str:
    s = str(val)
    if any(ch in s for ch in (" ", "#", '"', "'", ";")):
        return json.dumps(s, ensure_ascii=False)
    return s

updates = {
    "VOC_ITEM": voc["item"],
    "VOC_ITEMS": voc["items"],
    "VOC_CATEGORIA": voc["categoria"],
    "VOC_NOMBRE": voc["nombre"],
    "OCULTAR_CONTEO": "true" if m.get("ocultar_conteo", True) else "false",
    "CURRENCY_CODE": m.get("currency_code", "MXN"),
    "TOOLS_ENABLED": m.get("tools_enabled", "catalogo,citas,policies"),
    "CATALOGO_CTA_MODO": cta.get("modo", "cita"),
    "CATALOGO_CTA_TITULO": cta.get("titulo", ""),
    "CATALOGO_CTA_LABEL": cta.get("label", ""),
    "CATALOGO_CTA_URL": cta.get("url", ""),
    "CORPUS_DIR": m["corpus_dir"],
    "BUSINESS_NAME": m["business_name"],
    "CHAT_SYSTEM_PROMPT": m["system_prompt"],
    "CATALOGO_NOTAS": m.get("catalogo_notas", ""),
}

lineas = env_path.read_text(encoding="utf-8").splitlines()
vistas = set()
nuevas = []
for l in lineas:
    if l and not l.lstrip().startswith("#") and "=" in l:
        k = l.split("=", 1)[0].strip()
        if k in updates and k not in vistas:
            nuevas.append(f"{k}={fmt(updates[k])}")
            vistas.add(k)
            continue
    nuevas.append(l)

for k, v in updates.items():
    if k not in vistas:
        nuevas.append(f"{k}={fmt(v)}")

tmp = env_path.with_suffix(".env.tmp")
tmp.write_text("\n".join(nuevas) + "\n", encoding="utf-8")
os.chmod(tmp, 0o600)
os.replace(tmp, env_path)
PY

echo "[giro] recreando catalogo, appointments, orchestrator, policies y admin…"
dc up -d --force-recreate catalogo appointments orchestrator policies admin || exit 1
for svc in catalogo appointments orchestrator policies admin; do
  printf '  esperando %-13s' "$svc"
  wait_healthy "$svc" 120 && echo " OK" || { echo " FALLO"; exit 1; }
done

echo "[giro] indexando políticas de $CORPUS en el RAG…"
dc exec -T policies python -c "import urllib.request, json; r = urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:8092/ingesta', method='POST'), timeout=300); print('[giro] RAG:', json.load(r))" || exit 1

echo "[giro] listo: '$GIRO' ($NEGOCIO) activo en http://localhost:$(env_get PUBLIC_PORT || echo 8011)/"

#!/usr/bin/env bash
# Muestra —o aplica— el digest actual de cada imagen de terceros del compose.
#
#   bash scripts/pin-images.sh           # solo informa de que ha cambiado
#   bash scripts/pin-images.sh --aplicar # reescribe docker-compose.yml
#
# Por que existe: las imagenes van fijadas por DIGEST, no por etiqueta (S-a de
# docs/PENDIENTE.md). Eso impide que 'postgres:17-alpine' o 'litellm:main-stable'
# cambien de contenido bajo los pies sin que nadie lo pida — pero tambien
# significa que actualizar deja de ser automatico. Este script lo convierte en un
# acto deliberado y revisable: dice que cambiaria, y solo toca el fichero si se
# lo pides.
#
# Despues de aplicar: 'make down && make up' y 'make smoke'. Un digest nuevo es
# codigo nuevo corriendo en produccion; merece la misma verificacion.
source "$(dirname "$0")/lib.sh"

APLICAR=0
[ "${1:-}" = "--aplicar" ] && APLICAR=1

# Las lineas son de la forma:  image: repo@sha256:…  # repo:etiqueta
# Sin 'mapfile': el bash de macOS es el 3.2 y no lo tiene.
LISTA="$(grep -E '^[[:space:]]*image:[[:space:]]+[^[:space:]]+@sha256:[0-9a-f]+[[:space:]]+#' \
         docker-compose.yml | sort -u)"

[ -n "$LISTA" ] || { echo "[pin] no hay imagenes fijadas por digest"; exit 0; }

cambios=0
while IFS= read -r ln; do
  [ -n "$ln" ] || continue
  actual="$(printf '%s' "$ln" | sed 's/.*image:[[:space:]]*\([^[:space:]]*\).*/\1/')"
  etiqueta="$(printf '%s' "$ln" | sed 's/.*#[[:space:]]*//')"

  echo "[pin] consultando ${etiqueta}…"
  if ! docker pull -q "$etiqueta" >/dev/null 2>&1; then
    warn "no se pudo descargar $etiqueta (¿sin red?)"; continue
  fi
  nuevo="$(docker image inspect "$etiqueta" --format '{{index .RepoDigests 0}}' 2>/dev/null)"
  [ -n "$nuevo" ] || { warn "$etiqueta no expone digest"; continue; }

  if [ "$nuevo" = "$actual" ]; then
    ok "$etiqueta sin cambios"
  else
    cambios=$((cambios+1))
    printf '  %sNUEVO%s %s\n         %s\n      -> %s\n' \
      "$C_WARN" "$C_OFF" "$etiqueta" "$actual" "$nuevo"
    if [ "$APLICAR" = "1" ]; then
      # El digest solo lleva [0-9a-f:@/.-], asi que es seguro como patron de sed.
      if sed --version >/dev/null 2>&1; then sed -i    "s|${actual}|${nuevo}|g" docker-compose.yml
      else                                   sed -i '' "s|${actual}|${nuevo}|g" docker-compose.yml; fi
    fi
  fi
done <<EOF
$LISTA
EOF

echo
if [ "$cambios" -eq 0 ]; then
  echo "[pin] todo al dia."
elif [ "$APLICAR" = "1" ]; then
  echo "[pin] $cambios imagen(es) actualizadas en docker-compose.yml."
  echo "[pin] AHORA: make down && make up && make smoke"
else
  echo "[pin] $cambios imagen(es) tienen version nueva. Para aplicarlo:"
  echo "      bash scripts/pin-images.sh --aplicar"
fi

#!/usr/bin/env bash
# Genera services/nginx/conf.d/allowed_origins.map a partir de ALLOWED_ORIGINS (.env).
# Lee solo esa variable: no hace `source .env` para no depender del quoting del resto.
set -euo pipefail
cd "$(dirname "$0")/.."

[ -f .env ] || { echo "ERROR: falta .env (copia .env.example)"; exit 1; }

ALLOWED_ORIGINS="$(sed -n 's/^ALLOWED_ORIGINS=//p' .env | head -1 | sed 's/^"//; s/"$//')"

OUT="services/nginx/conf.d/allowed_origins.map"
mkdir -p "$(dirname "$OUT")"

{
  echo "# GENERADO por scripts/gen-origins.sh — no editar a mano."
  echo "# Fuente: ALLOWED_ORIGINS en .env"
  echo "# Mapea cada Origin permitido a si mismo; lo no listado queda en cadena vacia."
  if [ -n "${ALLOWED_ORIGINS}" ]; then
    IFS=',' read -r -a origins <<< "${ALLOWED_ORIGINS}"
    for o in "${origins[@]}"; do
      o="$(echo "$o" | tr -d '[:space:]')"
      [ -z "$o" ] && continue
      printf '"%s" "%s";\n' "$o" "$o"
    done
  fi
} > "$OUT"

echo "[gen-origins] $(grep -c '^"' "$OUT" || echo 0) origen(es) permitido(s) -> $OUT"

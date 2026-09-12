#!/usr/bin/env bash
# Respalda ANTES de una operacion destructiva, y no sigue si no puede.
#
#   bash scripts/respaldo-previo.sh "borrar los volumenes"
#
# Regla 11 de docs/PLAN.md y §1 de CLAUDE.md: nunca se borra una base, un .env o
# un equivalente sin copia previa. Esto es la regla hecha codigo — porque una
# regla que solo vive en un documento se la salta cualquiera con prisa. Yo el
# primero: se escribio despues de perder BACKUP_PASSPHRASE por un --forzar.
#
# La copia va en la MISMA operacion que el borrado, no como paso manual previo.
source "$(dirname "$0")/lib.sh"
require_env

QUE="${1:-una operación destructiva}"

echo "[respaldo-previo] se va a $QUE."

if [ -z "$(dc ps -q postgres 2>/dev/null)" ]; then
  # Sin stack en pie no hay nada que volcar. Puede ser legitimo (ya estaba
  # parado) o puede ser el peor momento posible para borrar volumenes a ciegas.
  warn "el stack no está levantado: no se puede respaldar ahora"
  echo "[respaldo-previo] Si hay datos en los volúmenes, levántalo y vuelve a"
  echo "                  intentarlo:  make up && make backup"
  printf '[respaldo-previo] continuar SIN respaldo? [escribe BORRAR] '
  read -r r
  [ "$r" = "BORRAR" ] || { echo "[respaldo-previo] cancelado"; exit 1; }
  exit 0
fi

echo "[respaldo-previo] respaldando primero…"
bash scripts/backup.sh || {
  bad "el respaldo FALLÓ. No se continúa."
  echo "[respaldo-previo] Arregla el respaldo antes de borrar nada."
  exit 1
}
ok "respaldo hecho. Ahora sí se puede $QUE."

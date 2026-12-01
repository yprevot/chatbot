#!/usr/bin/env bash
# Respalda las dos bases del stack: la del chat y la de la agencia.
#
#   bash scripts/backup.sh
#
# CIFRADO (S-d). Un volcado de este stack lleva TODAS las conversaciones y los
# datos de contacto de las citas. Antes quedaba en un .gz con permisos 0600, que
# protege del vecino de escritorio pero no del disco: cualquiera que se lleve el
# portatil, el Time Machine o la copia que subiste a Drive lo lee entero.
#
# LIMITE HONESTO: si la frase de paso vive en .env, y .env vive en el mismo
# disco, quien se lleve el disco entero se lleva las dos cosas. Esto protege los
# respaldos que VIAJAN —a la nube, a un USB, a un correo— y al que consigue la
# carpeta backups/ sin el .env. Para protegerte tambien del disco, pon la clave
# fuera: BACKUP_KEY_FILE=/Volumes/llavero/chatbot.key
source "$(dirname "$0")/lib.sh"
require_env
mkdir -p backups
STAMP="$(date +%Y%m%d-%H%M%S)-$$"

CIFRAR="$(env_get BACKUP_CIFRAR || echo true)"
KEY_FILE="$(env_get BACKUP_KEY_FILE || true)"
PASS="$(env_get BACKUP_PASSPHRASE || true)"

if [ "$CIFRAR" = "true" ]; then
  command -v openssl >/dev/null || { echo "[backup] falta openssl y BACKUP_CIFRAR=true"; exit 1; }
  if [ -n "${KEY_FILE:-}" ]; then
    [ -f "$KEY_FILE" ] || { echo "[backup] BACKUP_KEY_FILE apunta a $KEY_FILE y no existe"; exit 1; }
    PASS="$(cat "$KEY_FILE")"
  fi
  if [ -z "${PASS:-}" ] || [ "$PASS" = "cambiar-esto" ]; then
    echo "[backup] BACKUP_PASSPHRASE esta vacia o sin cambiar."
    echo "         Genera una:  openssl rand -base64 32"
    echo "         y guardala FUERA de este equipo: sin ella el respaldo no se abre."
    exit 1
  fi
fi

# -pbkdf2 con muchas iteraciones: sin eso, openssl usa una derivacion de clave
# de los años noventa y una frase de paso corta se rompe por fuerza bruta.
sellar() {  # lee de stdin, escribe en $1
  if [ "$CIFRAR" = "true" ]; then
    gzip | openssl enc -aes-256-cbc -pbkdf2 -iter 600000 -salt -pass env:BK_PASS -out "$1"
  else
    gzip > "$1"
  fi
}

ext() { [ "$CIFRAR" = "true" ] && echo "sql.gz.enc" || echo "sql.gz"; }

export BK_PASS="${PASS:-}"

echo "[backup] volcando Postgres (chat)…"
f="backups/${STAMP}-chat.$(ext)"
dc exec -T postgres pg_dumpall -U "$(env_get POSTGRES_USER)" | sellar "$f" || exit 1
echo "[backup] -> $f ($(du -h "$f" | cut -f1))"

if [ -n "$(dc ps -q agencia-db 2>/dev/null)" ]; then
  echo "[backup] volcando Postgres (agencia)…"
  f="backups/${STAMP}-agencia.$(ext)"
  dc exec -T agencia-db pg_dumpall -U "$(env_get AGENCIA_DB_USER)" | sellar "$f" || exit 1
  echo "[backup] -> $f ($(du -h "$f" | cut -f1))"
else
  echo "[backup] agencia-db no esta levantada; se omite"
fi

unset BK_PASS
chmod 600 backups/*.gz backups/*.enc 2>/dev/null || true

if [ "$CIFRAR" = "true" ]; then
  echo "[backup] cifrado AES-256-CBC (PBKDF2, 600k iteraciones)."
  echo "         Sin la frase de paso estos ficheros NO se pueden restaurar."
  echo "         Comprueba que se restauran de verdad:  make restore-verificar"
else
  echo "[backup] SIN CIFRAR (BACKUP_CIFRAR=false). Estos .gz llevan todas las"
  echo "         conversaciones y los datos de contacto en claro."
fi

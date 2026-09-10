#!/usr/bin/env bash
# Restaura un respaldo. Dos modos:
#
#   bash scripts/restore.sh --verificar   # SEGURO: restaura en una base de usar
#                                         # y tirar y comprueba que sale entero
#   bash scripts/restore.sh               # DESTRUCTIVO: sobrescribe las bases
#
#   RESTORE_CHAT=backups/2026...-chat.sql.gz.enc bash scripts/restore.sh
#
# Por que existe --verificar (S-e): un respaldo que no has restaurado nunca no es
# un respaldo, es un fichero. Pero "probar el restore" no puede exigir arriesgar
# los datos de verdad, porque entonces no se prueba nunca. Este modo levanta un
# Postgres desechable, vuelca el respaldo dentro, cuenta lo que ha entrado y lo
# destruye. Se puede correr cuando quieras, y por eso se corre.
source "$(dirname "$0")/lib.sh"
require_env

MODO="${1:-restaurar}"
CHAT="${RESTORE_CHAT:-$(ls -1t backups/*-chat.sql.gz.enc backups/*-chat.sql.gz 2>/dev/null | head -1)}"
AGENCIA="${RESTORE_AGENCIA:-$(ls -1t backups/*-agencia.sql.gz.enc backups/*-agencia.sql.gz 2>/dev/null | head -1)}"

[ -n "${CHAT:-}" ] || { echo "[restore] no hay respaldos en backups/. Ejecuta: make backup"; exit 1; }

# Descifra si hace falta y escupe SQL por stdout. Un .enc sin frase de paso no
# es un error raro: es el caso normal de quien perdio la clave, y merece un
# mensaje que lo diga.
abrir() {
  local f="$1"
  case "$f" in
    *.enc)
      local pass kf
      kf="$(env_get BACKUP_KEY_FILE || true)"
      if [ -n "${kf:-}" ] && [ -f "$kf" ]; then pass="$(cat "$kf")"
      else pass="$(env_get BACKUP_PASSPHRASE || true)"; fi
      [ -n "${pass:-}" ] || { echo "[restore] $f esta cifrado y no hay BACKUP_PASSPHRASE" >&2; return 1; }
      BK_PASS="$pass" openssl enc -d -aes-256-cbc -pbkdf2 -iter 600000 \
        -pass env:BK_PASS -in "$f" 2>/dev/null | gunzip
      ;;
    *) gunzip -c "$f" ;;
  esac
}

# ── Modo verificacion: base de usar y tirar ────────────────────────────────
if [ "$MODO" = "--verificar" ]; then
  CT="chatbot-restore-check"
  PW="verificacion-efimera"
  echo "[verificar] respaldo: $CHAT"

  docker rm -f "$CT" >/dev/null 2>&1 || true
  # Misma version mayor que produccion; si no, el volcado puede no aplicar.
  IMG="$(grep -E '^\s*image:.*# postgres:' docker-compose.yml | head -1 | sed 's/.*image:[[:space:]]*\([^[:space:]]*\).*/\1/')"
  [ -n "$IMG" ] || IMG="postgres:17-alpine"

  echo "[verificar] levantando Postgres desechable ($IMG)…"
  docker run -d --name "$CT" -e POSTGRES_PASSWORD="$PW" "$IMG" >/dev/null
  # tmpfs no: el contenedor se borra igual y asi no dependemos de la plataforma.

  # OJO con esperar solo a pg_isready: durante initdb el entrypoint levanta un
  # servidor TEMPORAL, corre los scripts de inicio, lo para y arranca el
  # definitivo. pg_isready dice "listo" en esa fase y luego el socket desaparece
  # unos segundos — que es justo cuando entraria el volcado. Se espera a una
  # consulta de verdad, y a que se mantenga.
  listo=0
  for i in $(seq 1 60); do
    if docker exec "$CT" psql -U postgres -tAc 'SELECT 1' >/dev/null 2>&1; then
      sleep 2
      docker exec "$CT" psql -U postgres -tAc 'SELECT 1' >/dev/null 2>&1 && { listo=1; break; }
    fi
    sleep 1
  done
  [ "$listo" = "1" ] \
    || { bad "el Postgres desechable no acabo de arrancar"; docker rm -f "$CT" >/dev/null; exit 1; }

  echo "[verificar] descifrando y restaurando…"
  if ! abrir "$CHAT" | docker exec -i "$CT" psql -q -U postgres -d postgres >/tmp/restore-check.log 2>&1; then
    bad "el volcado no se pudo aplicar (ver /tmp/restore-check.log)"
    docker rm -f "$CT" >/dev/null; exit 1
  fi

  # Que exista la base no basta: lo que se comprueba es que hay DATOS dentro.
  DB="$(env_get CHATBOT_DB_NAME || echo chatbot)"
  filas="$(docker exec "$CT" psql -tAq -U postgres -d "$DB" \
           -c "SELECT count(*) FROM chat_messages" 2>/dev/null || echo "?")"
  tablas="$(docker exec "$CT" psql -tAq -U postgres -d "$DB" \
           -c "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'" 2>/dev/null || echo "?")"

  if [ "$filas" = "?" ] || [ "$tablas" = "?" ]; then
    bad "la base '$DB' no quedo utilizable tras restaurar"
    docker rm -f "$CT" >/dev/null; exit 1
  fi

  ok "base '$DB' restaurada: $tablas tablas/vistas, $filas mensajes"
  docker rm -f "$CT" >/dev/null
  echo "[verificar] el respaldo SE PUEDE restaurar. Contenedor desechable eliminado."
  exit 0
fi

# ── Modo destructivo ────────────────────────────────────────────────────────
echo "[restore] ATENCION: se va a sobrescribir el contenido de las bases."
echo "[restore] Si solo quieres comprobar que el respaldo sirve, cancela y usa:"
echo "[restore]     make restore-verificar"
printf '[restore] restaurar %s ? [escribe SI] ' "$CHAT"
read -r r; [ "$r" = "SI" ] || { echo "[restore] cancelado"; exit 1; }

echo "[restore] chat <- $CHAT"
abrir "$CHAT" | dc exec -T postgres psql -U "$(env_get POSTGRES_USER)" -d postgres

if [ -n "${AGENCIA:-}" ] && [ -n "$(dc ps -q agencia-db 2>/dev/null)" ]; then
  echo "[restore] agencia <- $AGENCIA"
  abrir "$AGENCIA" | dc exec -T agencia-db psql -U "$(env_get AGENCIA_DB_USER)" -d postgres
fi

echo "[restore] listo. Comprueba con: make smoke"

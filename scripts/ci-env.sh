#!/usr/bin/env bash
# Genera un .env con secretos aleatorios a partir de .env.example.
#
#   bash scripts/ci-env.sh            # crea .env si no existe
#   bash scripts/ci-env.sh --forzar   # lo reescribe aunque exista
#   ENV_FILE=/otro/sitio bash scripts/ci-env.sh
#
# Para CI y para arrancar en una maquina nueva. NO toca un .env que ya exista
# salvo que se pida: sobrescribir las contraseñas de un stack en marcha lo deja
# sin poder conectar a sus propias bases, y ese error se diagnostica fatal.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."

DEST="${ENV_FILE:-.env}"
if [ -f "$DEST" ] && [ "${1:-}" != "--forzar" ]; then
  echo "[ci-env] $DEST ya existe; no se toca (usa --forzar para reescribirlo)"
  exit 0
fi

# Copia ANTES de sobrescribir. Aprendido por las malas: ejecutar esto con
# --forzar sobre un .env configurado regenera todas las contraseñas, y las de un
# stack en marcha dejan de coincidir con las de sus propias bases. Peor aun,
# BACKUP_PASSPHRASE no vive en ningun contenedor: al perderla, los respaldos
# cifrados con ella se vuelven ilegibles para siempre.
#
# Los demas secretos si se pueden rescatar de `docker inspect`; ese no.
if [ -f "$DEST" ]; then
  COPIA="${DEST}.bak-$(date +%Y%m%d-%H%M%S)"
  cp "$DEST" "$COPIA"
  chmod 600 "$COPIA"
  echo "[ci-env] el anterior se guarda en $COPIA"
fi

# En Python y no en sed: BSD y GNU sed difieren justo en lo que hace falta aqui
# (sustituir la primera aparicion con un valor distinto cada vez), y un script
# que solo funciona en Linux no sirve para arrancar en el Mac del dueño.
DEST="$DEST" python3 - <<'PY'
import os, pathlib, secrets
dest = pathlib.Path(os.environ["DEST"])
texto = pathlib.Path(".env.example").read_text()

# Un secreto DISTINTO por marcador: reutilizar uno haria que reventar una
# credencial las reventara todas.
n = 0
while "cambiar-esto" in texto:
    texto = texto.replace("cambiar-esto", secrets.token_hex(24), 1)
    n += 1
    if n > 60:
        raise SystemExit("[ci-env] demasiadas sustituciones; aborto")

dest.write_text(texto)
print(f"[ci-env] {dest} generado con {n} secretos aleatorios")
PY

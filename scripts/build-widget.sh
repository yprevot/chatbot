#!/usr/bin/env bash
# Copia el widget de src/ a dist/ (paso reproducible; sin minificado por ahora).
source "$(dirname "$0")/lib.sh"
mkdir -p services/widget/dist
cp services/widget/src/chat-widget.js services/widget/dist/chat-widget.js
chmod a+r services/widget/dist/chat-widget.js
bytes=$(wc -c < services/widget/dist/chat-widget.js | tr -d ' ')
echo "[widget] dist/chat-widget.js — ${bytes} bytes"
# Objetivo subido de 25 a 30 KB en la Fase 15: el widget gano las opciones
# pulsables (huecos de cita). Sigue sin dependencias ni build obligatorio.
[ "$bytes" -lt 30720 ] || echo "[widget] AVISO: supera el objetivo de 30 KB"

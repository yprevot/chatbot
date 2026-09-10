#!/usr/bin/env bash
# Genera el bloque TLS de nginx —y, si se pide, un certificado de desarrollo.
#
#   bash scripts/gen-tls.sh              # segun TLS_ENABLED de .env
#   bash scripts/gen-tls.sh --autofirmado # crea un cert local y activa TLS
#
# S-i. El stack escucha en loopback y ahi el texto en claro da igual. Deja de
# darlo el dia que se mueva, y ese dia nadie se acuerda de configurar TLS: por
# eso queda preparado y a un interruptor de distancia, no como tarea pendiente.
#
# Sigue el patron de gen-origins.sh: el fichero se genera en el HOST y se monta
# de solo lectura. Determinista e inspeccionable, y no depende de que el bit de
# ejecucion sobreviva a un bind mount desde macOS.
source "$(dirname "$0")/lib.sh"
require_env

OUT="services/nginx/conf.d/tls.conf"
CERT_DIR="services/nginx/certs"
mkdir -p "$(dirname "$OUT")" "$CERT_DIR"

if [ "${1:-}" = "--autofirmado" ]; then
  command -v openssl >/dev/null || { echo "[tls] falta openssl"; exit 1; }
  echo "[tls] generando certificado autofirmado para desarrollo…"
  openssl req -x509 -newkey rsa:2048 -nodes -days 365 \
    -keyout "$CERT_DIR/dev.key" -out "$CERT_DIR/dev.crt" \
    -subj "/CN=localhost" -addext "subjectAltName=DNS:localhost,IP:127.0.0.1" 2>/dev/null
  chmod 600 "$CERT_DIR/dev.key"
  env_set TLS_ENABLED true
  env_set TLS_CERT /etc/nginx/certs/dev.crt
  env_set TLS_KEY  /etc/nginx/certs/dev.key
  echo "[tls] cert en $CERT_DIR/dev.crt (365 dias). El navegador avisara: es autofirmado."
fi

HAB="$(env_get TLS_ENABLED || echo false)"
CERT="$(env_get TLS_CERT || echo /etc/nginx/certs/dev.crt)"
KEY="$(env_get TLS_KEY  || echo /etc/nginx/certs/dev.key)"

if [ "$HAB" != "true" ]; then
  # Fichero vacio, no ausente: nginx monta conf.d entero y un fichero que falta
  # rompe el arranque.
  printf '# TLS desactivado (TLS_ENABLED=false en .env).\n# Para activarlo: bash scripts/gen-tls.sh --autofirmado\n' > "$OUT"
  echo "[tls] desactivado -> $OUT vacio"
  exit 0
fi

MAXBODY="$(env_get CHAT_MAX_BODY || echo 32k)"
cat > "$OUT" <<CONF
# Generado por scripts/gen-tls.sh — no editar a mano.
server {
    listen 443 ssl;
    http2 on;
    server_name _;
    server_tokens off;

    ssl_certificate     ${CERT};
    ssl_certificate_key ${KEY};
    # Solo TLS 1.2+. Los protocolos viejos no se "soportan por compatibilidad":
    # se quitan, porque el cliente que los necesita es el atacante.
    ssl_protocols       TLSv1.2 TLSv1.3;
    ssl_prefer_server_ciphers off;
    ssl_session_cache   shared:SSL:10m;
    ssl_session_timeout 1h;

    # HSTS solo aqui, nunca en el :80 — anunciarlo por HTTP no aporta nada y
    # puede dejar clavado un dominio que todavia no sirve HTTPS.
    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;

    client_max_body_size ${MAXBODY};
    client_body_timeout 30s;
    access_log /var/log/nginx/access.log json_chat;
    resolver 127.0.0.11 valid=10s ipv6=off;

    # Exactamente el mismo cuerpo que el :80. Se incluye en vez de duplicarlo:
    # dos copias divergen, y la que se queda vieja es siempre la de HTTPS.
    include /etc/nginx/conf.d/comun.inc;
}
CONF
echo "[tls] activado -> $OUT (cert: $CERT)"
echo "[tls] recuerda publicar el puerto: TLS_PORT en .env y 'make up'"

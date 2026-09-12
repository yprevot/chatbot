#!/usr/bin/env bash
# Genera los PNG del logo a partir del SVG. C-logo.
#
#   bash scripts/gen-iconos.sh
#
# Los navegadores modernos usan el SVG directamente, pero macOS no: al "Añadir
# al Dock" desde Safari, el icono sale del apple-touch-icon PNG. Sin el, en el
# Dock aparece una captura de la pagina, que a 64 px no se distingue de nada.
#
# Rasteriza con el Chromium que YA esta en el proyecto (servicio browser, C-b)
# en vez de pedir rsvg o ImageMagick: una dependencia nueva para generar cuatro
# ficheros que cambian una vez al año no sale a cuenta.
source "$(dirname "$0")/lib.sh"

docker image inspect chatbot-browser:local >/dev/null 2>&1 || {
  echo "[iconos] falta la imagen del navegador. Ejecuta primero: make test-widget"
  exit 1
}

cat > /tmp/gen-iconos.py <<'PY'
import base64, pathlib
from playwright.sync_api import sync_playwright

# 180: apple-touch-icon (Dock y pantalla de inicio de iOS).
# 512 y 192: manifiesto web, por si algun dia se instala como PWA.
# 32: respaldo .png para navegadores que ignoran el favicon SVG.
TAMANOS = [180, 512, 192, 32]
FUENTES = {"logo": "logo.svg", "logo-panel": "logo-panel.svg"}

with sync_playwright() as p:
    b = p.chromium.launch()
    for nombre, fichero in FUENTES.items():
        svg = pathlib.Path("/work", fichero).read_text()
        uri = "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()
        for n in TAMANOS:
            pg = b.new_page(viewport={"width": n, "height": n})
            # Fondo TRANSPARENTE salvo en el de 180: el Dock de macOS recorta a
            # una forma redondeada y un PNG transparente queda flotando raro.
            fondo = "#FFFFFF" if n == 180 else "transparent"
            relleno = int(n * 0.82)
            margen = (n - relleno) // 2
            pg.set_content(
                f'<body style="margin:0;background:{fondo};">'
                f'<img src="{uri}" width="{relleno}" '
                f'style="position:absolute;left:{margen}px;top:{margen}px"></body>')
            pg.wait_for_timeout(120)
            salida = f"/work/{nombre}-{n}.png"
            pg.screenshot(path=salida, omit_background=(fondo == "transparent"))
            pg.close()
            print(f"  {salida.split('/')[-1]}")
    b.close()
PY

echo "[iconos] rasterizando…"
docker run --rm --entrypoint python \
  -v "$ROOT/assets:/work" -v /tmp/gen-iconos.py:/g.py:ro \
  chatbot-browser:local /g.py
echo "[iconos] listo. Copia a los servicios: bash scripts/gen-iconos.sh --instalar"

if [ "${1:-}" = "--instalar" ]; then
  cp "$ROOT/assets/logo.svg"        "$ROOT/services/demo-site/public/logo.svg"
  cp "$ROOT/assets/logo-180.png"    "$ROOT/services/demo-site/public/apple-touch-icon.png"
  cp "$ROOT/assets/logo-32.png"     "$ROOT/services/demo-site/public/favicon.png"
  cp "$ROOT/assets/logo-192.png"    "$ROOT/services/demo-site/public/icon-192.png"
  cp "$ROOT/assets/logo-512.png"    "$ROOT/services/demo-site/public/icon-512.png"
  cp "$ROOT/assets/logo-panel.svg"  "$ROOT/services/admin/static/logo.svg"
  cp "$ROOT/assets/logo-panel-180.png" "$ROOT/services/admin/static/apple-touch-icon.png"
  cp "$ROOT/assets/logo-panel-32.png"  "$ROOT/services/admin/static/favicon.png"
  cp "$ROOT/assets/logo-panel-192.png" "$ROOT/services/admin/static/icon-192.png"
  cp "$ROOT/assets/logo-panel-512.png" "$ROOT/services/admin/static/icon-512.png"
  echo "[iconos] copiados a demo-site y admin."
fi

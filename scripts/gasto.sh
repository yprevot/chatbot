#!/usr/bin/env bash
# Gasto por servicio contra su presupuesto. C-g de docs/PENDIENTE.md.
#
#   bash scripts/gasto.sh            # informe
#   bash scripts/gasto.sh --avisar   # ademas SALE CON ERROR si alguna pasa del umbral
#
# Desde S-b cada servicio tiene su clave con tope, pero nadie mira el contador:
# LiteLLM corta cuando se agota y esa es toda la noticia que llega. Enterarse
# DESPUES es enterarse tarde — con el chat ya caido para los clientes.
#
# --avisar existe para engancharlo a cron o a una monitorizacion: el codigo de
# salida es la señal, no el texto. Sin el, el script informa y calla.
source "$(dirname "$0")/lib.sh"
require_env

MK="$(env_get LITELLM_MASTER_KEY)"
LL="http://127.0.0.1:$(env_get LITELLM_PORT || echo 4000)"
UMBRAL="$(env_get GASTO_UMBRAL_PCT || echo 75)"
AVISAR=0
[ "${1:-}" = "--avisar" ] && AVISAR=1

curl -sf --max-time 10 "$LL/health/liveliness" -H "Authorization: Bearer $MK" >/dev/null \
  || { echo "[gasto] el gateway no responde en $LL"; exit 1; }

SALIDA="$(curl -sf --max-time 20 "$LL/key/list?return_full_object=true" \
          -H "Authorization: Bearer $MK")" \
  || { echo "[gasto] no se pudo consultar el gasto"; exit 1; }

UMBRAL="$UMBRAL" AVISAR="$AVISAR" python3 - "$SALIDA" <<'PY'
import json, os, sys

umbral = float(os.environ["UMBRAL"])
d = json.loads(sys.argv[1])
claves = [k for k in (d.get("keys") or d.get("data") or []) if isinstance(k, dict)]

if not claves:
    print("[gasto] no hay claves virtuales. Ejecuta: make gateway-keys")
    raise SystemExit(0)

print(f"{'servicio':16} {'gasto':>10} {'tope':>10} {'usado':>7}")
print("─" * 48)
alerta = []
for k in sorted(claves, key=lambda x: str(x.get("key_alias"))):
    alias = str(k.get("key_alias") or "(sin alias)")
    gasto = float(k.get("spend") or 0)
    tope = k.get("max_budget")
    if not tope:
        print(f"{alias:16} {gasto:>10.4f} {'sin tope':>10} {'—':>7}")
        # Sin tope no hay nada que agotar, pero tampoco nada que avise. Se dice.
        alerta.append((alias, None, "sin presupuesto: nada le impide gastar"))
        continue
    pct = 100 * gasto / float(tope)
    marca = " ⚠" if pct >= umbral else ""
    print(f"{alias:16} {gasto:>10.4f} {float(tope):>10.2f} {pct:>6.1f}%{marca}")
    if pct >= umbral:
        alerta.append((alias, pct, f"lleva {pct:.0f}% de su presupuesto"))

print()
if not alerta:
    print(f"[gasto] todo por debajo del {umbral:.0f}%.")
    raise SystemExit(0)

for alias, pct, motivo in alerta:
    print(f"[gasto] AVISO · {alias}: {motivo}")
print("[gasto] Subir el tope: GW_BUDGET_<SERVICIO> en .env y `make gateway-keys --rotar`.")
# El codigo de salida es la señal para cron/monitorizacion.
raise SystemExit(2 if os.environ.get("AVISAR") == "1" else 0)
PY

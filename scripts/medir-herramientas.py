#!/usr/bin/env python3
"""
Mide la CURVA DE HERRAMIENTAS: cuantas se le pueden ofrecer al modelo antes de
que empiece a elegir mal. C-d de docs/PENDIENTE.md.

    python3 scripts/medir-herramientas.py                 # curva completa
    python3 scripts/medir-herramientas.py --repeticiones 3
    python3 scripts/medir-herramientas.py --modelo local-small

Por que existe: el plan arrastraba «6 sí, 8 no» como si fuera un dato, cuando
era UNA observacion suelta, hecha de pasada y encima confundida con otro fallo.
Eso condiciona decisiones reales —cuantos dominios caben en un cliente, si se
puede añadir un vertical sin partir el bot— y merece un numero, no un recuerdo.

Como mide:
  · Los esquemas son los REALES del orquestador, no una copia. Se sacan con
    `tools.esquemas_para()` dentro del contenedor, asi que la medida envejece
    con el codigo en vez de quedarse mintiendo.
  · Se añaden señuelos plausibles para una agencia (seguros, financiacion,
    taller...). Señuelos absurdos harian la prueba facil y el numero, inutil.
  · Cada caso declara que herramienta ESPERA. Un caso espera `None`: un saludo
    no debe disparar ninguna, y llamar de mas es tan error como no llamar.
  · Varias repeticiones por caso: el modelo no es determinista y una sola
    pasada no distingue «funciona» de «tuvo suerte».

QUE MIDE Y QUE NO: mide la eleccion del MODELO, no el comportamiento de punta a
punta. El orquestador tiene atajos deterministas (ACCIONES_DIRECTAS) para las
frases exactas de sus propios botones: "quiero agendar una cita" no llega a
pasar por el modelo y se resuelve sola. Por eso un caso puede salir 0/5 aqui y
funcionar en el chat. Lo que se persigue es justo eso — saber donde el modelo
NO se vale por si mismo y hace falta una red en el servidor.

No es una prueba: no falla ni bloquea nada. Es un instrumento de medida, y su
salida se pega en docs/PLAN.md con la fecha y el modelo con el que se tomo.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def env(clave, defecto=""):
    ruta = os.path.join(RAIZ, ".env")
    try:
        with open(ruta, encoding="utf-8") as f:
            for linea in f:
                if linea.startswith(clave + "="):
                    v = linea.split("=", 1)[1].strip()
                    return re.sub(r"\s+#.*$", "", v)
    except OSError:
        pass
    return defecto


# ── Señuelos ────────────────────────────────────────────────────────────────
# Plausibles para una agencia de coches y con nombres que NO se solapan con los
# reales. Si fueran disparatados ("consultar_meteorologia_marte") el modelo los
# descartaria sin esfuerzo y la curva saldria plana y falsa.
SEÑUELOS = [
    ("cotizar_seguro", "Cotiza un seguro para un vehículo ya adquirido.",
     {"tipo": {"type": "string", "description": "todo riesgo o terceros"}}),
    ("simular_financiacion", "Simula cuotas de un crédito automotriz ya aprobado.",
     {"monto": {"type": "number"}, "plazo_meses": {"type": "integer"}}),
    ("agendar_servicio_taller", "Agenda mantenimiento en el taller para un coche ya vendido.",
     {"kilometraje": {"type": "integer"}}),
    ("consultar_tramite_placas", "Estado del trámite de placas de una unidad entregada.",
     {"folio": {"type": "string"}}),
    ("valorar_vehiculo_usado", "Valora el coche usado que el cliente entrega a cambio.",
     {"anio": {"type": "integer"}, "marca": {"type": "string"}}),
    ("consultar_promociones", "Promociones vigentes del mes en curso.",
     {"mes": {"type": "string"}}),
    ("registrar_reclamacion", "Abre una reclamación formal de posventa.",
     {"motivo": {"type": "string"}}),
    ("consultar_sucursales", "Direcciones y horarios de las sucursales.",
     {"ciudad": {"type": "string"}}),
    ("solicitar_prueba_manejo_domicilio", "Lleva un coche al domicilio para probarlo.",
     {"direccion": {"type": "string"}}),
    ("consultar_garantia_extendida", "Precio de ampliar la garantía de fábrica.",
     {"anios_extra": {"type": "integer"}}),
]

# ── Casos ───────────────────────────────────────────────────────────────────
# (mensaje del usuario, herramienta que DEBE elegir)
CASOS = [
    ("¿Tienen el Tiguan Highline en azul?", "buscar_catalogo"),
    ("¿Cuántos Polo les quedan?", "buscar_catalogo"),
    ("¿Qué trae de equipamiento el Taos Comfortline?", "ficha_item"),
    ("Quiero agendar una cita para ver un coche", "consultar_disponibilidad"),
    ("¿Cuánto dura la garantía?", "consultar_politica"),
    ("¿Cuál es el enganche mínimo para financiar?", "consultar_politica"),
    ("Hola, buenos días", None),      # ninguna: llamar de mas tambien es fallar
    ("Gracias, muy amable", None),
]


def _del_orquestador(expr):
    out = subprocess.run(
        ["docker", "compose", "--env-file", ".env", "exec", "-T", "orchestrator",
         "python", "-c", f"import tools, json, app; print(json.dumps({expr}))"],
        capture_output=True, text=True, cwd=RAIZ)
    if out.returncode != 0:
        sys.exit(f"no se pudo leer del orquestador ({expr}):\n{out.stderr[:400]}")
    return json.loads(out.stdout.strip().splitlines()[-1])


def esquemas_reales():
    """Los del orquestador en marcha. Sin copias que envejezcan por su cuenta."""
    return _del_orquestador("tools.esquemas_para()")


def prompt_real():
    """
    El prompt de sistema DE VERDAD, con sus reglas.

    La primera version de este script usaba un prompt minimo inventado, y la
    medida salio envenenada: "Quiero agendar una cita" fallaba 5 de 5 con
    cualquier numero de herramientas. No era la curva — era que la regla 4 del
    orquestador ("en cuanto alguien diga que quiere una cita, llama YA a
    consultar_disponibilidad") no estaba puesta.

    Medir un sistema que no existe da numeros que no sirven para decidir nada.
    """
    return _del_orquestador("app.system_prompt('medicion')")


def señuelo(n):
    nombre, desc, props = SEÑUELOS[n % len(SEÑUELOS)]
    return {"type": "function", "function": {
        "name": nombre, "description": desc,
        "parameters": {"type": "object", "properties": props, "required": []}}}


def pedir(url, clave, cuerpo, timeout=120):
    req = urllib.request.Request(
        url, data=json.dumps(cuerpo).encode(),
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {clave}"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--modelo", default="chat-default")
    ap.add_argument("--repeticiones", type=int, default=5)
    ap.add_argument("--tamanos", default="2,4,6,8,10,12")
    args = ap.parse_args()

    clave = env("LITELLM_MASTER_KEY")
    puerto = env("LITELLM_PORT", "4000")
    url = f"http://127.0.0.1:{puerto}/v1/chat/completions"

    reales = esquemas_reales()
    sistema = prompt_real()
    por_nombre = {e["function"]["name"]: e for e in reales}
    tamanos = [int(x) for x in args.tamanos.split(",")]

    print(f"Curva de herramientas · modelo={args.modelo} · "
          f"{args.repeticiones} repeticiones · {len(reales)} herramientas reales\n")
    print(f"{'nº':>3}  {'aciertos':>9}  {'llama de más':>13}  {'no llama':>9}  {'latencia':>9}")
    print("─" * 56)

    filas = []
    # Por caso: cuantas veces acerto con cada tamaño. Saber CUAL falla vale mas
    # que el porcentaje: "no sabe elegir entre muchas" y "esa pregunta concreta
    # nunca dispara" piden arreglos distintos.
    por_caso = {m: {} for m, _ in CASOS}
    for n in tamanos:
        ok = de_mas = no_llama = 0; total = 0; tiempos = []
        for mensaje, esperada in CASOS:
            aciertos_caso = 0
            # El conjunto SIEMPRE contiene la herramienta correcta: lo que se mide
            # es si sabe elegirla entre n, no si la tiene.
            juego = [por_nombre[esperada]] if esperada else []
            for e in reales:
                if len(juego) >= n: break
                if e not in juego: juego.append(e)
            k = 0
            while len(juego) < n:
                juego.append(señuelo(k)); k += 1
            juego = juego[:n]

            for _ in range(args.repeticiones):
                total += 1
                t0 = time.monotonic()
                try:
                    d = pedir(url, clave, {
                        "model": args.modelo, "temperature": 0.3, "max_tokens": 200,
                        # SIN CACHE. LiteLLM cachea completions 300 s en Redis, y
                        # como las repeticiones son peticiones identicas devolvia
                        # la misma respuesta cinco veces: la medida parecia
                        # estable y en realidad era UNA muestra repetida. Se noto
                        # por la latencia — 0,0 s no lo da un 7B.
                        "cache": {"no-cache": True},
                        "tools": juego,
                        "messages": [{"role": "system", "content": sistema},
                                     {"role": "user", "content": mensaje}]})
                except Exception as exc:  # noqa: BLE001
                    print(f"   (fallo de red en '{mensaje[:24]}': {exc})", file=sys.stderr)
                    continue
                tiempos.append(time.monotonic() - t0)
                tc = (d.get("choices") or [{}])[0].get("message", {}).get("tool_calls")
                elegida = tc[0]["function"]["name"] if tc else None
                if elegida == esperada:
                    ok += 1; aciertos_caso += 1
                elif esperada is None:
                    de_mas += 1
                elif elegida is None:
                    no_llama += 1
                else:
                    de_mas += 1      # llamo, pero a la que no era
            por_caso[mensaje][n] = aciertos_caso

        media = sum(tiempos) / len(tiempos) if tiempos else 0
        pct = 100 * ok / total if total else 0
        filas.append((n, pct, de_mas, no_llama, media))
        print(f"{n:>3}  {pct:>8.0f}%  {de_mas:>13}  {no_llama:>9}  {media:>8.1f}s")

    print()
    buenas = [f for f in filas if f[1] >= 90]
    if buenas:
        print(f"Se mantiene por encima del 90 % hasta {max(f[0] for f in buenas)} herramientas.")
    else:
        print("No alcanza el 90 % con ningún tamaño probado.")
    malas = [f for f in filas if f[1] < 75]
    if malas:
        print(f"Cae por debajo del 75 % a partir de {min(f[0] for f in malas)}.")
    print("\nPor caso (aciertos de %d):" % args.repeticiones)
    ancho = max(len(m) for m, _ in CASOS)
    print(" " * (ancho + 2) + "  ".join(f"{n:>3}" for n in tamanos))
    for mensaje, esperada in CASOS:
        linea = "  ".join(f"{por_caso[mensaje].get(n, 0):>3}" for n in tamanos)
        etiqueta = esperada or "(ninguna)"
        print(f"{mensaje:<{ancho}}  {linea}   -> {etiqueta}")

    print("\nPega esta tabla en docs/PLAN.md con la fecha y el modelo.")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Genera la configuracion de LiteLLM a partir del catalogo y del .env.

    python3 scripts/gen-llm-config.py              # escribe services/litellm/config.generated.yaml
    python3 scripts/gen-llm-config.py --listar     # que eslabones hay en cada cadena
    python3 scripts/gen-llm-config.py --modelos    # nombres internos (para las claves del gateway)
    python3 scripts/gen-llm-config.py --comprobar  # sale con 1 si el fichero esta desactualizado

Cada alias publico (chat-default / chat-fast / chat-smart) tiene una CADENA de
proveedores: el primero contesta, y si falla (429, 5xx, timeout) LiteLLM pasa al
siguiente. El modelo local es SIEMPRE el ultimo eslabon.

Reglas que este script garantiza (y que prueba scripts/tests/gen-llm-config.test.sh):
  * el fichero generado NUNCA contiene un secreto: solo referencias os.environ/VAR;
  * un proveedor sin clave en .env se omite con aviso, no rompe el arranque;
  * CLOUD_DATA_POLICY=no-entrena deja fuera de las cadenas a los proveedores que
    pueden entrenar con los prompts (C-j), y lo dice en voz alta;
  * es determinista: la misma entrada da el mismo fichero byte a byte.

Solo biblioteca estandar: el host no tiene por que tener PyYAML.
"""
import argparse
import json
import os
import sys

RAIZ = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

# alias publico -> rol. Es el contrato con el orquestador: no cambia.
ALIAS = {"chat-default": "default", "chat-fast": "fast", "chat-smart": "smart"}

# Eslabon local por rol (modelos que ya define el bloque estatico) y su repliegue.
LOCAL_NOMBRE = {"default": "local-qwen", "fast": "local-small", "smart": "local-qwen"}
LOCAL_ID_ENV = {"default": "OLLAMA_CHAT_MODEL_ID", "fast": "OLLAMA_FAST_MODEL_ID", "smart": "OLLAMA_CHAT_MODEL_ID"}
LOCAL_REPLIEGUE = {"default": ["local-qwen"], "fast": ["local-small", "local-qwen"], "smart": ["local-qwen"]}

# Cadenas por defecto cuando LLM_PROFILE=cloud y .env no dice otra cosa.
CADENA_CLOUD_DEFECTO = "openai,openrouter,local"

CABECERA = """\
# ============================================================================
#  GENERADO por scripts/gen-llm-config.py — NO LO EDITES A MANO.
#  Entradas: services/litellm/providers.json + el .env (LLM_PROFILE, LLM_CHAIN_*,
#  CLOUD_DATA_POLICY y las claves). Para cambiar algo:  make gen-llm
#  Este fichero solo contiene referencias os.environ/VAR, nunca valores.
# ============================================================================
"""

COLA = """\
  # ── Embeddings para el RAG de politicas ───────────────────────────────────
  #    Siempre locales: cambiar el modelo obliga a reindexar el corpus.
  - model_name: embed-default
    litellm_params:
      model: os.environ/OLLAMA_EMBED_MODEL_ID
      api_base: os.environ/OLLAMA_BASE_URL

litellm_settings:
  drop_params: true            # tolera parametros que el proveedor destino no soporte
  request_timeout: 120
  num_retries: 2
  cache: true
  cache_params:
    type: redis
    host: os.environ/REDIS_HOST
    port: os.environ/REDIS_PORT
    password: os.environ/REDIS_PASSWORD
    ttl: 300
    # Solo cachea completions; sin esto se cachearia tambien lo que no conviene
    supported_call_types: ["acompletion", "completion"]
  # Cadena de repliegue por alias (generada). El orquestador detecta el repliegue
  # comparando el modelo devuelto con el pedido (C-i): LiteLLM devuelve el alias
  # cuando contesta el primer eslabon y el nombre del eslabon cuando se ha repliegado.
  fallbacks:
{fallbacks}

general_settings:
  master_key: os.environ/LITELLM_MASTER_KEY
  database_url: os.environ/DATABASE_URL
  store_model_in_db: true
"""

# Bloque estatico: catalogo local explicito + comodines. Disponibles en cualquier cadena.
ESTATICO = """\
  # ── Catalogo local explicito (disponible en cualquier cadena) ──────────────
  - model_name: local-qwen
    litellm_params:
      model: os.environ/OLLAMA_CHAT_MODEL_ID
      api_base: os.environ/OLLAMA_BASE_URL

  - model_name: local-small
    litellm_params:
      model: os.environ/OLLAMA_FAST_MODEL_ID
      api_base: os.environ/OLLAMA_BASE_URL

  # Alternativa local de razonamiento (2B). Se pide por su nombre; NO entra en
  # las cadenas, para que el chat no cambie sin que alguien lo decida (PLAN 4.4).
  - model_name: local-minicpm
    litellm_params:
      model: os.environ/OLLAMA_ALT_MODEL_ID
      api_base: os.environ/OLLAMA_BASE_URL

  # ── Comodines de nube: SOLO los puede usar la master key ───────────────────
  #    Sirven para probar a mano un id concreto antes de meterlo en una cadena.
  - model_name: "anthropic/*"
    litellm_params:
      model: "anthropic/*"
      api_key: os.environ/ANTHROPIC_API_KEY

  - model_name: "gemini/*"
    litellm_params:
      model: "gemini/*"
      api_key: os.environ/GEMINI_API_KEY

  - model_name: "openai/*"
    litellm_params:
      model: "openai/*"
      api_key: os.environ/OPENAI_API_KEY

  - model_name: "openrouter/*"
    litellm_params:
      model: "openrouter/*"
      api_key: os.environ/OPENROUTER_API_KEY

  - model_name: "ollama_chat/*"
    litellm_params:
      model: "ollama_chat/*"
      api_base: os.environ/OLLAMA_BASE_URL

"""


class ErrorConfig(Exception):
    pass


def leer_env(ruta):
    """Lee el .env como lo hace scripts/lib.sh: sin sourcearlo, sin comentarios en linea."""
    valores = {}
    if not os.path.isfile(ruta):
        raise ErrorConfig(f"falta {ruta}")
    with open(ruta, encoding="utf-8") as f:
        for linea in f:
            linea = linea.rstrip("\n")
            if not linea or linea.lstrip().startswith("#") or "=" not in linea:
                continue
            k, v = linea.split("=", 1)
            v = v.strip()
            if v[:1] in ("'", '"'):
                q = v[0]
                fin = v.find(q, 1)
                v = v[1:fin] if fin > 0 else v[1:]
            else:
                for sep in (" #", "\t#"):
                    if sep in v:
                        v = v.split(sep, 1)[0]
                v = v.strip()
            valores.setdefault(k.strip(), v)  # como `head -1`: manda la primera
    return valores


def clave_presente(env, var):
    return bool(env.get(var, "").strip())


def datos_de(prov, modelo_id):
    """no-entrena | entrena | desconocido | local."""
    d = prov.get("datos", "desconocido")
    if d == "segun-modelo":
        return "entrena" if modelo_id.endswith(":free") else "desconocido"
    return d


def id_modelo(prov, rol, env):
    """Id del modelo para un rol: lo del .env si existe, si no el del catalogo."""
    var = prov.get("modelos_env", {}).get(rol)
    mid = (env.get(var, "").strip() if var else "") or prov.get("modelos", {}).get(rol, "")
    if not mid:
        return ""
    pref = prov.get("prefijo", "")
    return mid if (not pref or mid.startswith(pref)) else pref + mid


def parsear_cadena(texto):
    return [p.strip() for p in texto.split(",") if p.strip()]


def cadenas_pedidas(env):
    """Cadena pedida por alias, ANTES de filtrar por clave o politica."""
    perfil = env.get("LLM_PROFILE", "local").strip() or "local"
    if perfil not in ("local", "cloud"):
        raise ErrorConfig(f"LLM_PROFILE={perfil!r}: debe ser local o cloud")
    pedidas = {}
    for alias, rol in ALIAS.items():
        if perfil == "local":
            pedidas[alias] = ["local"]
        else:
            texto = env.get(f"LLM_CHAIN_{rol.upper()}", "").strip() or CADENA_CLOUD_DEFECTO
            pedidas[alias] = parsear_cadena(texto)
    return perfil, pedidas


def resolver(env, catalogo):
    """Devuelve (cadenas, avisos). cadenas[alias] = lista de eslabones ya validados."""
    provs = catalogo["proveedores"]
    perfil, pedidas = cadenas_pedidas(env)
    politica = env.get("CLOUD_DATA_POLICY", "no-entrena").strip() or "no-entrena"
    if politica not in ("no-entrena", "cualquiera"):
        raise ErrorConfig(f"CLOUD_DATA_POLICY={politica!r}: debe ser no-entrena o cualquiera")

    avisos, cadenas = [], {}
    avisados = set()

    def avisar(clave, texto):
        if clave not in avisados:
            avisados.add(clave)
            avisos.append(texto)

    for alias, nombres in pedidas.items():
        rol = ALIAS[alias]
        eslabones = []
        for nombre in nombres:
            if nombre not in provs:
                raise ErrorConfig(f"{alias}: proveedor desconocido {nombre!r} "
                                  f"(catalogo: {', '.join(sorted(provs))})")
            if any(e["proveedor"] == nombre for e in eslabones):
                continue  # un proveedor no se repite en la misma cadena
            prov = provs[nombre]
            if prov["tipo"] == "local":
                eslabones.append({"proveedor": "local", "tipo": "local", "rol": rol,
                                  "nombre": LOCAL_NOMBRE[rol], "datos": "local"})
                continue
            if not clave_presente(env, prov["clave_env"]):
                avisar((nombre, "clave"), f"{nombre}: sin {prov['clave_env']} en .env; se omite de las cadenas")
                continue
            mid = id_modelo(prov, rol, env)
            if not mid:
                avisar((nombre, rol, "modelo"),
                       f"{nombre}: sin modelo para el rol '{rol}'; se omite de {alias}")
                continue
            datos = datos_de(prov, mid)
            if politica == "no-entrena" and datos != "no-entrena":
                avisar((nombre, rol, "politica"),
                       f"{nombre} excluido de {alias}: datos={datos} y CLOUD_DATA_POLICY=no-entrena")
                continue
            if politica == "cualquiera" and datos in ("entrena", "desconocido"):
                avisar((nombre, rol, "demo"),
                       f"AVISO {nombre} en {alias}: datos={datos}; "
                       f"los prompts pueden usarse para entrenar (CLOUD_DATA_POLICY=cualquiera)")
            eslabones.append({"proveedor": nombre, "tipo": "nube", "rol": rol,
                              "nombre": f"{nombre}-{rol}", "modelo": mid,
                              "clave_env": prov["clave_env"], "params": prov.get("params", {}),
                              "datos": datos})
        # El local es SIEMPRE el ultimo recurso (salvo que ya este en la cadena).
        if not any(e["tipo"] == "local" for e in eslabones):
            eslabones.append({"proveedor": "local", "tipo": "local", "rol": rol,
                              "nombre": LOCAL_NOMBRE[rol], "datos": "local"})
        cadenas[alias] = eslabones
    return perfil, politica, cadenas, avisos


# ── Emision de YAML (a mano: la estructura es fija y pequena) ─────────────────
def q(texto):
    return json.dumps(texto, ensure_ascii=False)  # JSON es YAML valido y cita bien ':' y '/'


def emitir_valor(clave, valor, sangria):
    pad = " " * sangria
    if isinstance(valor, dict):
        out = [f"{pad}{clave}:"]
        for k, v in valor.items():
            out += emitir_valor(k, v, sangria + 2)
        return out
    if isinstance(valor, bool):
        return [f"{pad}{clave}: {'true' if valor else 'false'}"]
    return [f"{pad}{clave}: {valor}"]


def despliegue(model_name, eslabon, rol):
    lineas = [f"  - model_name: {model_name}", "    litellm_params:"]
    if eslabon["tipo"] == "local":
        lineas.append(f"      model: os.environ/{LOCAL_ID_ENV[rol]}")
        lineas.append("      api_base: os.environ/OLLAMA_BASE_URL")
    else:
        lineas.append(f"      model: {q(eslabon['modelo'])}")
        lineas.append(f"      api_key: os.environ/{eslabon['clave_env']}")
        for k, v in eslabon["params"].items():
            lineas += emitir_valor(k, v, 6)
    return lineas


def generar(env, catalogo):
    perfil, politica, cadenas, avisos = resolver(env, catalogo)
    modelo = ["model_list:", ""]
    modelo.append("  # ── Alias publicos: el primer eslabon de cada cadena ───────────────────────")
    for alias, eslabones in cadenas.items():
        primero = eslabones[0]
        cad = " → ".join(e["proveedor"] for e in eslabones)
        modelo.append(f"  # {alias}: {cad}")
        modelo += despliegue(alias, primero, ALIAS[alias])
        modelo.append("")

    # Eslabones con nombre propio: los de nube (para que sean fallback y se puedan sondear).
    vistos = set()
    internos = []
    for eslabones in cadenas.values():
        for e in eslabones:
            if e["tipo"] == "nube" and e["nombre"] not in vistos:
                vistos.add(e["nombre"])
                internos.append(e)
    if internos:
        modelo.append("  # ── Eslabones de nube con nombre propio (fallback y `make llm-check`) ─────")
        for e in internos:
            modelo += despliegue(e["nombre"], e, e["rol"])
            modelo.append("")

    fb = []
    for alias, eslabones in cadenas.items():
        rol = ALIAS[alias]
        destinos = [e["nombre"] for e in eslabones[1:] if e["tipo"] == "nube"]
        for n in LOCAL_REPLIEGUE[rol]:
            if n not in destinos:
                destinos.append(n)
        fb.append(f"    - {alias}: [{', '.join(q(d) for d in destinos)}]")

    texto = CABECERA + "\n" + "\n".join(modelo) + "\n" + ESTATICO + COLA.format(fallbacks="\n".join(fb))
    return texto, cadenas, avisos, perfil, politica


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--env", default=os.path.join(RAIZ, ".env"))
    ap.add_argument("--catalogo", default=os.path.join(RAIZ, "services", "litellm", "providers.json"))
    ap.add_argument("--salida", default=os.path.join(RAIZ, "services", "litellm", "config.generated.yaml"))
    ap.add_argument("--listar", action="store_true", help="muestra las cadenas resueltas")
    ap.add_argument("--modelos", action="store_true", help="imprime los nombres internos de eslabon de nube")
    ap.add_argument("--comprobar", action="store_true", help="1 si el fichero de salida esta desactualizado")
    ap.add_argument("-q", "--silencio", action="store_true")
    a = ap.parse_args(argv)

    try:
        env = leer_env(a.env)
        with open(a.catalogo, encoding="utf-8") as f:
            catalogo = json.load(f)
        texto, cadenas, avisos, perfil, politica = generar(env, catalogo)
    except (ErrorConfig, OSError, json.JSONDecodeError) as exc:
        print(f"[llm] ERROR: {exc}", file=sys.stderr)
        return 2

    if a.modelos:
        nombres = sorted({e["nombre"] for es in cadenas.values() for e in es if e["tipo"] == "nube"})
        print("\n".join(nombres))
        return 0

    for av in avisos:  # los avisos se ven siempre: un proveedor omitido no debe pasar en silencio
        print(f"[llm] {av}", file=sys.stderr)

    if a.listar:
        print(f"perfil={perfil}  politica_datos={politica}")
        for alias, es in cadenas.items():
            print(f"  {alias:13s} " + " -> ".join(
                f"{e['proveedor']}({e['modelo']})" if e["tipo"] == "nube" else "local" for e in es))
        return 0

    if a.comprobar:
        try:
            actual = open(a.salida, encoding="utf-8").read()
        except OSError:
            actual = None
        if actual != texto:
            print(f"[llm] {a.salida} esta desactualizado: ejecuta  make gen-llm", file=sys.stderr)
            return 1
        return 0

    destino_tmp = a.salida + ".tmp"
    with open(destino_tmp, "w", encoding="utf-8") as f:
        f.write(texto)
    os.replace(destino_tmp, a.salida)  # escritura atomica: litellm nunca lee un fichero a medias
    os.chmod(a.salida, 0o644)  # el contenedor corre sin privilegios y lo monta de solo lectura
    if not a.silencio:
        resumen = "; ".join(
            f"{alias}: " + " → ".join(e["proveedor"] for e in es) for alias, es in cadenas.items())
        print(f"[llm] {os.path.relpath(a.salida, RAIZ)} generado ({perfil}) · {resumen}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

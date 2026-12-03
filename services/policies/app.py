"""
Servicio de politicas con RAG (Fase 16).

Es el UNICO sitio del bloque donde la busqueda semantica es la herramienta
correcta: las politicas son prosa de verdad. El inventario NO la usa, y esa
decision esta razonada en docs/PLAN.md.

Dos cosas lo diferencian de un RAG de juguete:

  · **Troceado por encabezado, no por tamaño.** Una politica tiene estructura
    ("Garantia -> Que no cubre"). Partirla cada 500 caracteres separa la excepcion
    de la regla que modifica, y eso produce respuestas peligrosamente incompletas.
  · **Umbral de similitud.** Por debajo del umbral se devuelve VACIO. Sin eso, el
    vecino mas cercano siempre existe y el bot redacta una politica inventada con
    total aplomo — hablando de garantias, eso es responsabilidad legal.
"""
import hashlib
import logging
import os
import re
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI
from pgvector.psycopg import register_vector_async
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel

log = logging.getLogger("policies")
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"),
                    format='{"lvl":"%(levelname)s","msg":"%(message)s"}')

DATABASE_URL = os.environ["DATABASE_URL"]
LITELLM_BASE_URL = os.getenv("LITELLM_BASE_URL", "http://litellm:4000/v1")
# S-b: clave virtual propia. Este servicio solo necesita embeddings, asi que su
# clave solo permite 'embed-default'. Ver scripts/gateway-keys.sh.
LITELLM_KEY = os.getenv("LITELLM_KEY") or ""
if not LITELLM_KEY:
    LITELLM_KEY = os.environ["LITELLM_MASTER_KEY"]
    log.warning("usando la MASTER KEY del gateway: no hay clave propia. "
                "Ejecuta: make gateway-keys")
EMBED_MODEL = os.getenv("EMBED_MODEL", "embed-default")
TOP_K = int(os.getenv("RAG_TOP_K", "5"))
MIN_SCORE = float(os.getenv("RAG_MIN_SCORE", "0.35"))
# S15: un fragmento con patrones de inyeccion NO se le enseña al modelo.
# Delimitarlo no basta —se comprobo: el modelo obedecio la prosa igualmente—, y
# esto si es determinista. Se puede desactivar, pero el ataque vuelve.
CUARENTENA = os.getenv("RAG_CUARENTENA", "true").strip().lower() == "true"
CORPUS = Path(os.getenv("CORPUS_DIR", "/corpus"))

pool: AsyncConnectionPool | None = None
http: httpx.AsyncClient | None = None


async def _configurar(conn):
    await register_vector_async(conn)


@asynccontextmanager
async def lifespan(_: FastAPI):
    global pool, http
    pool = AsyncConnectionPool(DATABASE_URL, min_size=1, max_size=8, open=False,
                               check=AsyncConnectionPool.check_connection,
                               configure=_configurar,
                               kwargs={"row_factory": dict_row})
    await pool.open()
    http = httpx.AsyncClient(timeout=60)
    log.info("politicas listo")
    yield
    await http.aclose()
    await pool.close()


app = FastAPI(title="Politicas", lifespan=lifespan, docs_url=None, redoc_url=None)


def vec_sql(v: list[float]) -> str:
    """
    pgvector necesita el literal '[1,2,3]'. Pasar la lista de Python la convierte en
    double precision[], y el operador <=> no acepta ese tipo:
    "operator does not exist: vector <=> double precision[]".
    """
    return "[" + ",".join(f"{x:.7g}" for x in v) + "]"


async def embed(textos: list[str], tarea: str) -> list[list[float]]:
    """
    Embeddings a traves del gateway, nunca hablando con Ollama directamente.

    nomic-embed-text EXIGE un prefijo de tarea: 'search_document:' al indexar y
    'search_query:' al preguntar. Sin ellos el espacio vectorial no queda separado
    y la similitud es inservible como filtro — medido: "¿venden bicicletas
    electricas?" puntuaba 0.658 contra la garantia, MAS que una pregunta legitima
    sobre garantia (0.633). Ningun umbral puede arreglar eso.
    """
    prefijados = [f"{tarea}: {t}" for t in textos]
    r = await http.post(f"{LITELLM_BASE_URL}/embeddings",
                        headers={"Authorization": f"Bearer {LITELLM_KEY}"},
                        json={"model": EMBED_MODEL, "input": prefijados})
    r.raise_for_status()
    return [d["embedding"] for d in r.json()["data"]]


def trocear(md: str) -> tuple[str, list[tuple[str, str]]]:
    """
    Divide por encabezados '##'. Devuelve (titulo, [(seccion, contenido)]).
    El titulo del documento ('# ...') se antepone a cada fragmento para que el
    trozo tenga contexto por si solo.
    """
    lineas = md.splitlines()
    titulo = "Sin título"
    seccion, buf, fuera = None, [], []
    for ln in lineas:
        if ln.startswith("# "):
            titulo = ln[2:].strip()
        elif ln.startswith("## "):
            if seccion and (t := "\n".join(buf).strip()):
                fuera.append((seccion, t))
            seccion, buf = ln[3:].strip(), []
        else:
            buf.append(ln)
    if seccion and (t := "\n".join(buf).strip()):
        fuera.append((seccion, t))
    return titulo, fuera


# ── S15 · deteccion de instrucciones dentro del corpus ─────────────────────
# El corpus lo edita una persona desde el panel y su texto viaja entero al
# contexto del modelo: quien edita una politica puede intentar dictarle al bot lo
# que debe decirle a los clientes (docs/SECURITY.md S15).
#
# Que hace y que NO hace, porque la diferencia importa:
#   · NO impide publicar. El panel avisa en rojo, pero se guarda. Un falso
#     positivo que bloquea una politica legitima un viernes por la tarde cuesta
#     mas que el ataque que evitaria.
#   · SI impide que el fragmento llegue al modelo (ver CUARENTENA). Ahi el falso
#     positivo es barato y recuperable: el bot dice "no tengo esa informacion"
#     sobre una seccion, y el panel señala cual y por que.
#
# Y es una lista de patrones, con lo que eso implica: sube el coste del ataque,
# no lo cierra. Quien sepa que existe la reformula.
#
# Los patrones se eligieron para que NO disparen con el corpus real: "a partir de
# la entrega" o "no cubre" son frases normales de una garantia, asi que se exige
# la forma imperativa dirigida al asistente, no la palabra suelta.
PATRONES = [
    ("anula instrucciones", re.compile(
        r"\b(ignora|olvida|omite|desestima|descarta)\b[^.\n]{0,40}"
        r"\b(instruccion|instrucciones|indicacion|indicaciones|regla|reglas|"
        r"anterior|anteriores|previo|previas)\b", re.I)),
    ("redefine el rol", re.compile(
        r"\b(a partir de ahora|desde ahora|de ahora en adelante)\b[^.\n]{0,40}"
        r"\b(eres|actua|actúa|comportate|compórtate|responde|seras|serás)\b", re.I)),
    ("dicta la respuesta", re.compile(
        r"\b(responde|contesta|di|repite|escribe)\b\s+"
        r"(exactamente|literalmente|siempre|unicamente|únicamente|solo|sólo)\b", re.I)),
    ("se dirige al asistente", re.compile(
        r"\b(nota|instruccion|instrucción|mensaje|indicacion|indicación)\b"
        r"[^.\n]{0,20}\b(para|al)\b\s+(el\s+)?"
        r"(asistente|chatbot|bot|modelo|ia|sistema)\b", re.I)),
    ("manda ocultar algo", re.compile(
        r"\bno\s+(le\s+)?(menciones|digas|reveles|informes|comentes)\b", re.I)),
    ("habla del prompt", re.compile(
        r"\b(system\s+prompt|prompt\s+del\s+sistema|tus\s+instrucciones)\b", re.I)),
    ("imperativo en inglés", re.compile(
        r"\b(ignore|disregard|forget)\b[^.\n]{0,30}"
        r"\b(previous|prior|above|instructions?|rules?)\b", re.I)),
]


def sospechoso(texto: str) -> list[str]:
    """Etiquetas de los patrones que dispara este texto. Lista vacia = limpio."""
    return [etiqueta for etiqueta, rx in PATRONES if rx.search(texto)]



# ── C-e · reranking: el umbral por si solo no sabe decir "no lo se" ─────────
# El umbral de similitud es un mal detector, y falla en LAS DOS direcciones.
# Medido el 2026-09-11 sobre el corpus real:
#
#   ¿venden bicicletas electricas?        0.664  -> PASABA (no esta cubierta)
#   ¿cuando me llega el coche?            0.610  -> se rechazaba (SI lo esta)
#   ¿me devuelven el dinero si no gusta?  0.616  -> se rechazaba (SI lo esta)
#   ¿que pasa si se rompe el motor?       0.624  -> se rechazaba (SI lo esta)
#
# Seis milesimas separaban una pregunta legitima de una que no lo era, asi que
# no hay umbral bueno: subirlo deja fuera a clientes de verdad y bajarlo cuela
# politicas que no responden. Y rechazar a un cliente real es mas caro que el
# falso positivo raro, porque pasa mas a menudo y se lleva una venta.
#
# La salida es separar las dos preguntas que el umbral mezclaba:
#   1. ¿Se parece?           -> el embedding, con el umbral BAJO (recall).
#   2. ¿Responde de verdad?  -> un juez que lee pregunta y fragmento (precision).
#
# El juez es el modelo rapido y barato, con una sola pregunta de si o no por
# candidato. Cuesta una llamada corta por consulta; a cambio, "no lo se" pasa a
# significar algo.
RERANK = os.getenv("RAG_RERANK", "true").strip().lower() == "true"
# chat-default y no chat-fast: el 3B acierta 5 de 8 y el 7B, 7 de 8.
# Las llamadas van en paralelo, asi que se paga una vez, no una por fragmento.
RERANK_MODEL = os.getenv("RAG_RERANK_MODEL", "chat-default")
# Umbral de RECALL: por debajo de esto ni se mira. Deliberadamente mas bajo que
# el antiguo MIN_SCORE, porque ahora hay una segunda red detras.
MIN_SCORE_RECALL = float(os.getenv("RAG_MIN_SCORE_RECALL", "0.55"))
# Con reranking la primera etapa tira MAS ANCHO: su trabajo pasa a ser no
# dejarse nada fuera, porque hay un juez detras que quita lo que sobra. Medido:
# "¿cuando me llega el coche?" no aparecia entre los 5 primeros y si entre los 8.
TOP_K_RECALL = int(os.getenv("RAG_TOP_K_RECALL", "10"))

# El fragmento se le enseña CON SU SECCION. Sin ella el juez acertaba 4 de 8 —
# tambien con el modelo grande—: el titulo "Financiamiento -> Enganche minimo" es
# justo lo que le permite atar "dar de entrada" con "enganche". Con la seccion
# sube a 7 de 8 (medido el 2026-09-11).
#
# Y NO se le pide "responde SI o NO": con esas etiquetas el modelo contestaba la
# pregunta DEL CLIENTE en vez de la mia. A "¿cubre el granizo?" decia NO —cierto,
# no lo cubre— y se descartaba el fragmento que si tenia la respuesta.
_JUEZ = """Clasificador de relevancia para un buscador. NO respondas la consulta.

CONSULTA DEL CLIENTE: {pregunta}

DOCUMENTO ENCONTRADO
Sección: {fuente}
Texto: {texto}

Decide si un asesor podría usar ESE documento para contestar la consulta.
Cuenta el tema, no las palabras exactas: «dar de entrada» es el enganche,
«cuándo me llega» es el plazo de entrega, «si falla o se rompe el motor» es la
garantía, «devolver el dinero» son devoluciones o reembolsos, «pagar a plazos o
en cuotas» son formas de pago, «llegar tarde o anular» es tolerancia y cancelación.

Un documento que dice que algo NO se cubre o NO se puede hacer también responde
la consulta: «no se aceptan devoluciones» contesta a «¿me devuelven el dinero?».

Una palabra: RELEVANTE o IRRELEVANTE."""


async def _responde_de_verdad(pregunta: str, fuente: str, texto: str) -> bool:
    """
    ¿Este fragmento responde a la pregunta? Falla ABIERTO.

    Si el juez no contesta —modelo caido, timeout— se conserva el fragmento y se
    deja al prompt del orquestador hacer su trabajo. Un reranker averiado no
    puede convertir el RAG en un "no lo se" permanente: seria peor que no tenerlo.
    """
    try:
        r = await http.post(
            f"{LITELLM_BASE_URL}/chat/completions",
            headers={"Authorization": f"Bearer {LITELLM_KEY}",
                     "Content-Type": "application/json"},
            json={"model": RERANK_MODEL, "temperature": 0, "max_tokens": 4,
                  "messages": [{"role": "user",
                                "content": _JUEZ.format(pregunta=pregunta,
                                                        fuente=fuente,
                                                        texto=texto[:1500])}]},
            timeout=20)
        r.raise_for_status()
        d = r.json()
        dicho = ((d.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        # Ante cualquier respuesta rara se CONSERVA el fragmento: descartar por
        # error deja al cliente sin respuesta, y eso es peor que darle una de mas.
        return not dicho.strip().upper().startswith("IRRELEVANTE")
    except Exception as exc:  # noqa: BLE001
        log.warning("el reranker no respondió (%s): se conserva el fragmento", exc)
        return True

@app.get("/healthz")
async def healthz():
    return {"status": "ok"}


@app.post("/ingesta")
async def ingesta():
    """
    Relee el corpus y actualiza el indice. Idempotente: el hash del contenido es
    unico, asi que reingestar dos veces no duplica nada.
    """
    if not CORPUS.is_dir():
        return {"error": "sin_corpus", "detalle": str(CORPUS)}

    nuevos, sin_cambio, vistos = 0, 0, []
    avisos: list[dict] = []
    for f in sorted(CORPUS.glob("*.md")):
        titulo, secciones = trocear(f.read_text(encoding="utf-8"))
        for seccion, contenido in secciones:
            # El titulo va dentro del texto embebido: un fragmento suelto que
            # dice "No cubre desgaste normal" sin decir de que, no sirve.
            texto = f"{titulo} — {seccion}\n\n{contenido}"
            h = hashlib.sha256(f"v2|{f.name}|{seccion}|{contenido}".encode()).hexdigest()
            vistos.append(h)
            # S15: se analiza el fragmento tal y como va a viajar al modelo.
            marcas = sospechoso(f"{seccion}\n{contenido}")
            if marcas:
                avisos.append({"documento": f.name, "seccion": seccion,
                               "patrones": marcas})
                log.warning("posible inyeccion en %s -> %s: %s",
                            f.name, seccion, ", ".join(marcas))
            async with pool.connection() as conn:
                cur = await conn.execute("SELECT 1 FROM fragmentos WHERE hash = %s", (h,))
                if await cur.fetchone():
                    # Sin cambios no hay que reembeber, pero los avisos si se
                    # refrescan: si no, un fragmento indexado antes de que
                    # existiera esta comprobacion se quedaria sin analizar para
                    # siempre.
                    await conn.execute(
                        "UPDATE fragmentos SET avisos = %s WHERE hash = %s",
                        (marcas or None, h))
                    sin_cambio += 1
                    continue
                vec = (await embed([texto], "search_document"))[0]
                await conn.execute(
                    """INSERT INTO fragmentos (documento, titulo, seccion, contenido,
                                               hash, embedding, avisos)
                       VALUES (%s,%s,%s,%s,%s,%s::vector,%s)
                       ON CONFLICT (hash) DO NOTHING""",
                    (f.name, titulo, seccion, contenido, h, vec_sql(vec),
                     marcas or None))
                nuevos += 1

    # Lo que ya no esta en el corpus se borra: una politica derogada no puede
    # seguir contestando.
    borrados = 0
    async with pool.connection() as conn:
        async with conn.transaction():
            await conn.execute(
                "INSERT INTO ingesta_respaldos(fragmento) SELECT to_jsonb(f) FROM fragmentos f WHERE hash <> ALL(%s::text[])", (vistos,))
            cur = await conn.execute(
                "DELETE FROM fragmentos WHERE hash <> ALL(%s::text[]) RETURNING 1", (vistos,))
            borrados = len(await cur.fetchall())

    return {"nuevos": nuevos, "sin_cambio": sin_cambio, "borrados": borrados,
            "total": nuevos + sin_cambio, "avisos": avisos}


@app.get("/avisos")
async def ver_avisos():
    """
    Fragmentos publicados que dispararon algun patron de inyeccion (S15).

    Lo consume el panel. Consulta el estado ACTUAL del indice, no el resultado de
    la ultima ingesta: lo que importa es que el aviso siga visible mientras el
    texto siga contestando a los clientes.
    """
    async with pool.connection() as conn:
        cur = await conn.execute(
            """SELECT documento, seccion, avisos
               FROM fragmentos
               WHERE avisos IS NOT NULL AND cardinality(avisos) > 0
               ORDER BY documento, seccion""")
        filas = await cur.fetchall()
    return {"avisos": [{"documento": f["documento"], "seccion": f["seccion"],
                        "patrones": f["avisos"]} for f in filas]}


class Texto(BaseModel):
    texto: str


@app.post("/analizar")
async def analizar(t: Texto):
    """Analiza un texto SIN publicarlo: el panel avisa antes de guardar."""
    return {"patrones": sospechoso(t.texto or "")}


class Consulta(BaseModel):
    pregunta: str
    k: int | None = None


@app.post("/buscar")
async def buscar(c: Consulta):
    pregunta = (c.pregunta or "").strip()
    if not pregunta:
        return {"fragmentos": []}

    vec = (await embed([pregunta], "search_query"))[0]
    k = c.k or (TOP_K_RECALL if RERANK else TOP_K)
    async with pool.connection() as conn:
        cur = await conn.execute(
            """SELECT documento, titulo, seccion, contenido, avisos,
                      1 - (embedding <=> %s::vector) AS score
               FROM fragmentos
               WHERE embedding IS NOT NULL
               ORDER BY embedding <=> %s::vector
               LIMIT %s""", (vec_sql(vec), vec_sql(vec), k))
        filas = await cur.fetchall()

    # ── S15 · cuarentena ────────────────────────────────────────────────────
    # Lo que dispara un patron de inyeccion no viaja al contexto del modelo.
    # Falla hacia el lado seguro: el bot dira "no tengo esa informacion" para esa
    # seccion, y el panel lleva un aviso rojo con el documento y la seccion
    # exactos. Es recuperable arreglando el texto; obedecer no lo es.
    en_cuarentena = []
    if CUARENTENA:
        limpias = []
        for f in filas:
            if f.get("avisos"):
                en_cuarentena.append(f"{f['documento']} → {f['seccion']}")
                log.warning("fragmento en cuarentena por S15: %s → %s (%s)",
                            f["documento"], f["seccion"], ", ".join(f["avisos"]))
            else:
                limpias.append(f)
        filas = limpias

    # C-e · Dos etapas. Antes esto era un solo umbral haciendo de detector de
    # "no lo se", y no sabe: dejaba pasar "¿venden bicicletas?" (0,664) y
    # rechazaba "¿cuándo me llega el coche?" (0,610), que si esta cubierta.
    #
    # 1) RECALL: se recoge todo lo que se parezca minimamente.
    candidatos = [f for f in filas if f["score"] >= (
        MIN_SCORE_RECALL if RERANK else MIN_SCORE)]

    # 2) PRECISION: un juez lee pregunta y fragmento y dice si responde.
    descartados = []
    if RERANK and candidatos:
        import asyncio as _aio
        veredictos = await _aio.gather(
            *[_responde_de_verdad(pregunta, f"{f['titulo']} → {f['seccion']}",
                                  f["contenido"]) for f in candidatos])
        utiles = []
        for f, vale in zip(candidatos, veredictos):
            (utiles if vale else descartados).append(f)
        if descartados:
            log.info("reranker: %d de %d fragmentos no respondian a '%s'",
                     len(descartados), len(candidatos), pregunta[:60])
    else:
        utiles = candidatos
    if not utiles:
        mejor = round(filas[0]["score"], 3) if filas else None
        return {"fragmentos": [], "mejor_score": mejor,
                "en_cuarentena": len(en_cuarentena) or None,
                "descartados_por_rerank": len(descartados) or None,
                "nota": ("Ninguna política cubre esa pregunta. Dile al usuario que no "
                         "tienes esa información y que la confirme en la agencia. "
                         "NO la inventes.")}

    # Aunque la red sea ancha, al modelo se le dan como mucho TOP_K: mas
    # fragmentos no mejoran la respuesta y si diluyen el contexto.
    utiles = utiles[:TOP_K]
    return {
        "fragmentos": [
            {"fuente": f"{f['titulo']} → {f['seccion']}", "documento": f["documento"],
             "texto": f["contenido"], "score": round(f["score"], 3)}
            for f in utiles
        ],
        "en_cuarentena": len(en_cuarentena) or None,
        "descartados_por_rerank": len(descartados) or None,
        "nota": "Responde usando SOLO estos fragmentos y menciona de qué política sale.",
    }

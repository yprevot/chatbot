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
LITELLM_MASTER_KEY = os.environ["LITELLM_MASTER_KEY"]
EMBED_MODEL = os.getenv("EMBED_MODEL", "embed-default")
TOP_K = int(os.getenv("RAG_TOP_K", "5"))
MIN_SCORE = float(os.getenv("RAG_MIN_SCORE", "0.35"))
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
                        headers={"Authorization": f"Bearer {LITELLM_MASTER_KEY}"},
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
    for f in sorted(CORPUS.glob("*.md")):
        titulo, secciones = trocear(f.read_text(encoding="utf-8"))
        for seccion, contenido in secciones:
            # El titulo va dentro del texto embebido: un fragmento suelto que
            # dice "No cubre desgaste normal" sin decir de que, no sirve.
            texto = f"{titulo} — {seccion}\n\n{contenido}"
            h = hashlib.sha256(f"v2|{f.name}|{seccion}|{contenido}".encode()).hexdigest()
            vistos.append(h)
            async with pool.connection() as conn:
                cur = await conn.execute("SELECT 1 FROM fragmentos WHERE hash = %s", (h,))
                if await cur.fetchone():
                    sin_cambio += 1
                    continue
                vec = (await embed([texto], "search_document"))[0]
                await conn.execute(
                    """INSERT INTO fragmentos (documento, titulo, seccion, contenido,
                                               hash, embedding)
                       VALUES (%s,%s,%s,%s,%s,%s::vector)
                       ON CONFLICT (hash) DO NOTHING""",
                    (f.name, titulo, seccion, contenido, h, vec_sql(vec)))
                nuevos += 1

    # Lo que ya no esta en el corpus se borra: una politica derogada no puede
    # seguir contestando.
    borrados = 0
    if vistos:
        async with pool.connection() as conn:
            cur = await conn.execute(
                "DELETE FROM fragmentos WHERE hash <> ALL(%s) RETURNING 1", (vistos,))
            borrados = len(await cur.fetchall())

    return {"nuevos": nuevos, "sin_cambio": sin_cambio, "borrados": borrados,
            "total": nuevos + sin_cambio}


class Consulta(BaseModel):
    pregunta: str
    k: int | None = None


@app.post("/buscar")
async def buscar(c: Consulta):
    pregunta = (c.pregunta or "").strip()
    if not pregunta:
        return {"fragmentos": []}

    vec = (await embed([pregunta], "search_query"))[0]
    k = c.k or TOP_K
    async with pool.connection() as conn:
        cur = await conn.execute(
            """SELECT documento, titulo, seccion, contenido,
                      1 - (embedding <=> %s::vector) AS score
               FROM fragmentos
               WHERE embedding IS NOT NULL
               ORDER BY embedding <=> %s::vector
               LIMIT %s""", (vec_sql(vec), vec_sql(vec), k))
        filas = await cur.fetchall()

    # El umbral es lo que separa "no lo se" de una politica inventada.
    utiles = [f for f in filas if f["score"] >= MIN_SCORE]
    if not utiles:
        mejor = round(filas[0]["score"], 3) if filas else None
        return {"fragmentos": [], "mejor_score": mejor,
                "nota": ("Ninguna política cubre esa pregunta. Dile al usuario que no "
                         "tienes esa información y que la confirme en la agencia. "
                         "NO la inventes.")}

    return {
        "fragmentos": [
            {"fuente": f"{f['titulo']} → {f['seccion']}", "documento": f["documento"],
             "texto": f["contenido"], "score": round(f["score"], 3)}
            for f in utiles
        ],
        "nota": "Responde usando SOLO estos fragmentos y menciona de qué política sale.",
    }

"""
Servicio de catálogo y existencias (Fase 19).

Genérico a propósito: sirve a una agencia de coches, una barbería, un taller o
una tienda. Lo que cambia entre negocios son los DATOS y el vocabulario, no este
código. Ver docs/PLAN.md §13.

  catalogo_item = QUÉ ofreces      (un Polo Highline, un corte de pelo)
  existencias   = UNIDADES físicas (este coche con este VIN)

Un item sin existencias se considera disponible mientras esté activo: es el caso
de los servicios. Uno con existencias, solo si le queda alguna unidad libre.

Lo más delicado del servicio sigue siendo la RESOLUCIÓN DE NOMBRES: corregir en
silencio manda a un cliente a ver el coche equivocado. Solo la coincidencia exacta
pasa sin preguntar.
"""
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Query
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

log = logging.getLogger("catalogo")
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"),
                    format='{"lvl":"%(levelname)s","msg":"%(message)s"}')

DATABASE_URL = os.environ["DATABASE_URL"]
UMBRAL = float(os.getenv("MATCH_UMBRAL", "0.3"))

# Vocabulario: lo único que hay que tocar para cambiar de negocio, y en la Fase 20
# pasará a venir de la configuración del cliente en vez de del entorno.
V_ITEM = os.getenv("VOC_ITEM", "vehículo")
V_ITEMS = os.getenv("VOC_ITEMS", "vehículos")
V_CATEGORIA = os.getenv("VOC_CATEGORIA", "modelo")
V_NOMBRE = os.getenv("VOC_NOMBRE", "versión")
OCULTAR_CONTEO = os.getenv("OCULTAR_CONTEO", "true").lower() == "true"

_VACIOS = {"null", "none", "nil", "undefined", "n/a", "na", "nan", "-", ""}

pool: AsyncConnectionPool | None = None


def limpio(v: str | None) -> str | None:
    """Descarta los centinelas textuales que rellena el modelo (defecto 21)."""
    return None if v is None or v.strip().lower() in _VACIOS else v.strip()


@asynccontextmanager
async def lifespan(_: FastAPI):
    global pool
    pool = AsyncConnectionPool(DATABASE_URL, min_size=1, max_size=8, open=False,
                               check=AsyncConnectionPool.check_connection,
                               kwargs={"row_factory": dict_row})
    await pool.open()
    log.info("catálogo listo")
    yield
    await pool.close()


app = FastAPI(title="Catálogo", lifespan=lifespan, docs_url=None, redoc_url=None)


# ── Resolución de nombres ───────────────────────────────────────────────────
async def resolver(texto: str, campo: str) -> dict:
    """
    campo: 'categoria' | 'nombre'. Devuelve {estado, valor, candidatos}.

      exacto      -> seguir
      sugerencia  -> PREGUNTAR «¿te refieres a X?» y esperar
      ambiguo     -> preguntar cuál
      desconocido -> no lo ofrecemos
    """
    if not texto:
        return {"estado": "desconocido"}
    col = "categoria" if campo == "categoria" else "nombre"
    async with pool.connection() as c:
        cur = await c.execute(
            f"""SELECT DISTINCT {col} AS v FROM catalogo_item
                WHERE activo AND lower(unaccent({col})) = lower(unaccent(%s))""", (texto,))
        if (r := await cur.fetchone()):
            return {"estado": "exacto", "valor": r["v"]}

        cur = await c.execute(
            "SELECT destino FROM item_alias WHERE tipo=%s AND lower(unaccent(alias))=lower(unaccent(%s))",
            (campo, texto))
        if (r := await cur.fetchone()):
            return {"estado": "sugerencia", "valor": r["destino"], "escrito": texto}

        cur = await c.execute(
            f"""SELECT DISTINCT {col} AS v,
                       similarity(lower(unaccent({col})), lower(unaccent(%s))) AS s
                FROM catalogo_item
                WHERE activo AND similarity(lower(unaccent({col})), lower(unaccent(%s))) > %s
                ORDER BY s DESC LIMIT 3""", (texto, texto, UMBRAL))
        filas = await cur.fetchall()

    if not filas:
        return {"estado": "desconocido", "escrito": texto}
    if len(filas) == 1 or filas[0]["s"] - filas[1]["s"] >= 0.15:
        return {"estado": "sugerencia", "valor": filas[0]["v"], "escrito": texto}
    return {"estado": "ambiguo", "candidatos": [f["v"] for f in filas], "escrito": texto}


async def resolver_color(texto: str) -> dict:
    """Los colores viven en existencias.atributos. Trigramas + distancia de edición:
    los primeros no captan transposiciones ('rooj' vs 'rojo')."""
    if not texto:
        return {"estado": "desconocido"}
    async with pool.connection() as c:
        cur = await c.execute(
            """SELECT DISTINCT atributos->>'color' AS color FROM existencias
               WHERE unaccent(lower(atributos->>'color')) LIKE unaccent(lower(%s))""",
            (f"%{texto}%",))
        if await cur.fetchall():
            return {"estado": "exacto", "valor": texto}
        cur = await c.execute(
            """SELECT color,
                      greatest(similarity(unaccent(lower(color)), unaccent(lower(%s))),
                               similarity(unaccent(lower(split_part(color,' ',1))), unaccent(lower(%s)))) AS trg,
                      levenshtein(unaccent(lower(split_part(color,' ',1))), unaccent(lower(%s))) AS dist
               FROM (SELECT DISTINCT atributos->>'color' AS color FROM existencias
                     WHERE atributos ? 'color') c
               WHERE greatest(similarity(unaccent(lower(color)), unaccent(lower(%s))),
                              similarity(unaccent(lower(split_part(color,' ',1))), unaccent(lower(%s)))) > 0.25
                  OR levenshtein(unaccent(lower(split_part(color,' ',1))), unaccent(lower(%s))) <= 2
               ORDER BY dist ASC, trg DESC LIMIT 1""",
            (texto, texto, texto, texto, texto, texto))
        cerca = await cur.fetchone()
    if not cerca:
        return {"estado": "desconocido", "escrito": texto}
    return {"estado": "sugerencia", "valor": cerca["color"], "escrito": texto}


def confirmar(campo: str, r: dict) -> dict:
    etiqueta = {"categoria": V_CATEGORIA, "nombre": V_NOMBRE, "color": "color"}[campo]
    return {
        "confirmar": {"campo": campo, "escrito": r.get("escrito"), "sugerencia": r.get("valor")},
        "resultados": [],
        "nota": (f"NO busques todavía. El usuario escribió '{r.get('escrito')}' como "
                 f"{etiqueta} y probablemente quiso decir '{r.get('valor')}'. Pregúntaselo "
                 f"tal cual («¿te refieres a {r.get('valor')}?») y espera a que confirme."),
    }


def _cta_catalogo() -> tuple[dict | None, str]:
    """CTA del catálogo según modelo de negocio: cita | url | lead | ninguno."""
    modo = os.getenv("CATALOGO_CTA_MODO", "cita").strip().lower()
    titulo = os.getenv("CATALOGO_CTA_TITULO", "").strip()
    label = os.getenv("CATALOGO_CTA_LABEL", "").strip()
    url = os.getenv("CATALOGO_CTA_URL", "").strip()
    if modo == "ninguno":
        return None, ""
    if modo == "url" and url.startswith(("http://", "https://")):
        return (
            {"type": "acciones", "titulo": titulo or "¿Te interesa?",
             "opciones": [{"id": "cta_url", "label": label or "Ver planes y registro", "url": url}]},
            " Si le interesa avanzar, invítalo a usar el enlace que aparece debajo.",
        )
    if modo == "lead":
        return (
            {"type": "acciones", "titulo": titulo or "¿Quieres que te contactemos?",
             "opciones": [{"id": "lead", "label": label or "Solicitar contacto",
                           "valor": "Quiero que me contacten"}]},
            " Termina ofreciéndole dejar sus datos para que un asesor lo contacte.",
        )
    return (
        {"type": "acciones", "titulo": titulo or "¿Quieres verlo?",
         "opciones": [{"id": "agendar", "label": label or "Agendar una cita",
                       "valor": "Quiero agendar una cita"}]},
        " Termina ofreciéndole agendar una cita.",
    )


@app.get("/healthz")
async def healthz():
    return {"status": "ok"}


@app.get("/catalogo")
async def catalogo():
    """La taxonomía. El orquestador la usa para construir el prompt sin duplicarla."""
    async with pool.connection() as c:
        cur = await c.execute(
            """SELECT categoria, array_agg(nombre ORDER BY orden, nombre) AS nombres
               FROM catalogo_item WHERE activo
               GROUP BY categoria
               ORDER BY MIN(orden), categoria""")
        cats = await cur.fetchall()
        cur_col = await c.execute(
            """SELECT DISTINCT atributos->>'color' AS color
               FROM existencias
               WHERE atributos ? 'color' AND COALESCE(atributos->>'color', '') <> ''
               ORDER BY 1""")
        colores = [r["color"] for r in await cur_col.fetchall()]
        cur_dur = await c.execute(
            """SELECT categoria, nombre, duracion_min
               FROM catalogo_item
               WHERE activo AND duracion_min IS NOT NULL
               ORDER BY orden, nombre""")
        duraciones = await cur_dur.fetchall()
        cur_keys = await c.execute(
            """SELECT DISTINCT k
               FROM existencias e, LATERAL jsonb_object_keys(e.atributos) AS k
               WHERE k <> 'color' ORDER BY 1""")
        claves_existencias = [r["k"] for r in await cur_keys.fetchall()]
    return {"vocabulario": {"item": V_ITEM, "items": V_ITEMS,
                            "categoria": V_CATEGORIA, "nombre": V_NOMBRE},
            "categorias": cats,
            "colores": colores,
            "duraciones": duraciones,
            "claves_existencias": claves_existencias}


@app.get("/items")
async def items(categoria: str | None = None, nombre: str | None = None,
                color: str | None = None, variante: str | None = None,
                precio_max: float | None = Query(None, ge=0),
                incluir_conteo: bool = False):
    """
    Disponibilidad, NO inventario. Una agencia no dice «tengo 4»: dice «sí, tenemos».
    Si el número no está en la respuesta, el modelo no puede soltarlo.
    """
    categoria, nombre, color, variante = map(limpio, (categoria, nombre, color, variante))

    if categoria:
        r = await resolver(categoria, "categoria")
        if r["estado"] == "ambiguo":
            return {"ambiguo": True, "escrito": categoria, "candidatos": r["candidatos"],
                    "resultados": [],
                    "nota": f"Pregúntale a cuál de estos {V_CATEGORIA}s se refiere."}
        if r["estado"] == "sugerencia":
            return confirmar("categoria", r)
        if r["estado"] == "desconocido":
            async with pool.connection() as c:
                cur = await c.execute(
                    "SELECT DISTINCT categoria FROM catalogo_item WHERE activo ORDER BY categoria")
                disponibles = [x["categoria"] for x in await cur.fetchall()]
            return {"resultados": [], "escrito": categoria, "opciones": disponibles,
                    "respuesta_sugerida": (f"No trabajamos «{categoria}». Lo que tenemos es: "
                                           f"{', '.join(disponibles)}."),
                    "nota": "Empieza copiando 'respuesta_sugerida' y pregúntale si alguno le interesa."}
        categoria = r["valor"]

    if nombre:
        r = await resolver(nombre, "nombre")
        if r["estado"] == "sugerencia":
            return confirmar("nombre", r)
        if r["estado"] == "desconocido":
            return {"resultados": [], "escrito": nombre,
                    "nota": f"No existe la {V_NOMBRE} '{nombre}'."}
        nombre = r["valor"]

    color_pedido = color
    if color:
        r = await resolver_color(color)
        if r["estado"] == "sugerencia":
            return confirmar("color", r)
        if r["estado"] == "desconocido":
            return {"resultados": [], "escrito": color,
                    "nota": f"No manejamos ningún color parecido a '{color}'."}

    cond, args = ["d.disponible"], []
    if categoria:
        cond.append("d.categoria = %s"); args.append(categoria)
    if nombre:
        cond.append("d.nombre = %s"); args.append(nombre)
    if color:
        cond.append("EXISTS (SELECT 1 FROM existencias e WHERE e.item_id=d.id "
                    "AND e.estado='disponible' AND unaccent(lower(e.atributos->>'color')) "
                    "LIKE unaccent(lower(%s)))"); args.append(f"%{color}%")
    if variante:
        if ":" in variante:
            vk, _, vv = variante.partition(":")
            vk, vv = vk.strip(), vv.strip()
            cond.append(
                "(unaccent(lower(COALESCE(d.atributos->>%s, ''))) LIKE unaccent(lower(%s)) "
                "OR EXISTS (SELECT 1 FROM existencias e WHERE e.item_id=d.id "
                "AND e.estado='disponible' "
                "AND unaccent(lower(COALESCE(e.atributos->>%s, ''))) LIKE unaccent(lower(%s))))"
            )
            args.extend([vk, f"%{vv}%", vk, f"%{vv}%"])
        else:
            cond.append(
                "(EXISTS (SELECT 1 FROM jsonb_each_text(d.atributos) kv "
                "WHERE unaccent(lower(kv.value)) LIKE unaccent(lower(%s))) "
                "OR EXISTS (SELECT 1 FROM existencias e, jsonb_each_text(e.atributos) kv "
                "WHERE e.item_id=d.id AND e.estado='disponible' "
                "AND unaccent(lower(kv.value)) LIKE unaccent(lower(%s))))"
            )
            args.extend([f"%{variante}%", f"%{variante}%"])
    if precio_max:
        cond.append("d.precio_desde <= %s"); args.append(precio_max)

    async with pool.connection() as c:
        cur = await c.execute(f"""
            SELECT d.* FROM disponibilidad_item d
            WHERE {' AND '.join(cond)} ORDER BY d.orden, d.nombre""", args)
        filas = await cur.fetchall()

    resultados = []
    for f in filas:
        r = {"categoria": f["categoria"], "nombre": f["nombre"], "disponible": True,
             "atributos": f["atributos"]}
        if f["precio_desde"] is not None:
            r["precio_desde"] = float(f["precio_desde"])
            r["precio_hasta"] = float(f["precio_hasta"])
        if f["colores"]:
            r["colores"] = f["colores"]
        if f["duracion_min"]:
            r["duracion_min"] = f["duracion_min"]
        if incluir_conteo or not OCULTAR_CONTEO:
            r["unidades_libres"] = f["unidades_libres"]
        resultados.append(r)

    cta_ui, cta_nota = _cta_catalogo()
    if resultados:
        que = " ".join(x for x in (categoria, nombre) if x) or "lo que buscaba"
        res_ok: dict = {
            "disponible": True,
            "respuesta_sugerida": f"Sí, tenemos {que} disponible" +
                                  ("s" if len(resultados) > 1 else "") + ".",
            "resultados": resultados,
            "nota": ("HAY DISPONIBILIDAD. Empieza copiando 'respuesta_sugerida' tal cual "
                     "y añade detalles o precio si vienen a cuento." + cta_nota +
                     " Si preguntó cuántos, la respuesta sigue siendo "
                     "'respuesta_sugerida': el número no se da."),
        }
        if cta_ui:
            res_ok["ui"] = cta_ui
        return res_ok

    salida = {"disponible": False, "resultados": [],
              "nota": "No hay disponibilidad con esos criterios."}
    if (color or variante or precio_max) and (categoria or nombre):
        base, bargs = ["d.disponible"], []
        if categoria:
            base.append("d.categoria = %s"); bargs.append(categoria)
        if nombre:
            base.append("d.nombre = %s"); bargs.append(nombre)
        async with pool.connection() as c:
            cur = await c.execute(f"""
                SELECT sum(unidades_libres) AS n,
                       array_agg(DISTINCT x) FILTER (WHERE x IS NOT NULL) AS colores
                FROM disponibilidad_item d LEFT JOIN LATERAL unnest(d.colores) AS x ON true
                WHERE {' AND '.join(base)}""", bargs)
            b = await cur.fetchone()
        if b and b["n"] and color_pedido:
            que = " ".join(x for x in (categoria, nombre) if x)
            salida["en_otros_colores"] = b["colores"]
            salida["respuesta_sugerida"] = (
                f"En {color_pedido} no lo tenemos ahora mismo, pero sí tenemos {que} "
                f"disponible en {', '.join(b['colores'] or [])}.")
            salida["nota"] = ("Empieza copiando 'respuesta_sugerida'." + cta_nota +
                              " No digas que no tenemos el producto, y no des cifras.")
            if cta_ui:
                salida["ui"] = cta_ui
    return salida


@app.get("/ficha")
async def ficha(categoria: str, nombre: str | None = None):
    r = await resolver(limpio(categoria) or "", "categoria")
    if r["estado"] == "ambiguo":
        return {"ambiguo": True, "candidatos": r["candidatos"], "resultados": []}
    if r["estado"] == "sugerencia":
        return confirmar("categoria", r)
    if r["estado"] == "desconocido":
        return {"resultados": [], "nota": f"No trabajamos «{categoria}»."}

    args, filtro = [r["valor"]], ""
    if (nombre := limpio(nombre)):
        rn = await resolver(nombre, "nombre")
        if rn["estado"] == "sugerencia":
            return confirmar("nombre", rn)
        if rn["estado"] == "exacto":
            filtro = " AND nombre = %s"; args.append(rn["valor"])

    async with pool.connection() as c:
        cur = await c.execute(f"""
            SELECT categoria, nombre, descripcion, atributos, duracion_min,
                   disponible, precio_desde, precio_hasta
            FROM disponibilidad_item WHERE categoria = %s{filtro} ORDER BY nombre""", args)
        filas = await cur.fetchall()
    for f in filas:
        for k in ("precio_desde", "precio_hasta"):
            if f[k] is not None:
                f[k] = float(f[k])
    return {"resultados": filas}

"""Herramientas del dominio catálogo (Fases 14, 19 y desacoplamiento genérico)."""
import logging
import os
import time
from typing import Any

from .registry import Cliente, dominios_activos, herramienta, pedir

log = logging.getLogger("orchestrator.tools.catalogo")

BASE = os.getenv("CATALOGO_URL", "http://catalogo:8090")
CACHE_TTL = float(os.getenv("CATALOGO_CACHE_TTL", "60"))

# Compatibilidad cuando el servicio catálogo aún no respondió (p. ej. pruebas
# unitarias sin red). En ejecución real `cargar_catalogo()` lo sustituye por lo
# que devuelva GET /catalogo.
MODELOS = ["Polo", "Jetta", "Tera", "Taos", "Tiguan", "Touareg"]
VERSIONES = ["Trendline", "Comfortline", "Highline"]

_PERFIL_VACIO: dict[str, Any] = {
    "vocabulario": {"item": "opción", "items": "opciones",
                    "categoria": "categoría", "nombre": "nombre"},
    "mapa": {},
    "categorias": [],
    "nombres": [],
    "colores": [],
    "claves_existencias": [],
    "duraciones": {},
    "duraciones_nombre": {},
    "cargado": False,
}

_PERFIL_DEFECTO: dict[str, Any] = {
    "vocabulario": {"item": "vehículo", "items": "vehículos",
                    "categoria": "modelo", "nombre": "versión"},
    "mapa": {m: list(VERSIONES) for m in MODELOS},
    "categorias": list(MODELOS),
    "nombres": list(VERSIONES),
    "colores": ["blanco", "negro", "gris", "azul", "rojo", "verde",
                "plata", "amarillo", "naranja", "beige", "café"],
    "claves_existencias": [],
    "duraciones": {},
    "duraciones_nombre": {},
    "cargado": False,
}

_perfil: dict[str, Any] | None = None
_expira_en: float = 0.0


def _normalizar_perfil(data: dict[str, Any]) -> dict[str, Any]:
    voc = data.get("vocabulario") or {}
    vocabulario = {
        "item": str(voc.get("item") or "opción"),
        "items": str(voc.get("items") or "opciones"),
        "categoria": str(voc.get("categoria") or "categoría"),
        "nombre": str(voc.get("nombre") or "nombre"),
    }
    mapa: dict[str, list[str]] = {}
    nombres: list[str] = []
    vistos: set[str] = set()
    for fila in data.get("categorias") or []:
        cat = str(fila.get("categoria") or "").strip()
        if not cat:
            continue
        opts = [str(n).strip() for n in (fila.get("nombres") or []) if str(n).strip()]
        lista_cat = mapa.setdefault(cat, [])
        for n in opts:
            if n not in lista_cat:
                lista_cat.append(n)
            if n not in vistos:
                vistos.add(n)
                nombres.append(n)
    colores = [str(c).strip() for c in (data.get("colores") or []) if str(c).strip()]
    claves_ex = [str(k).strip() for k in (data.get("claves_existencias") or []) if str(k).strip()]
    duraciones: dict[tuple[str, str], int] = {}
    por_nom: dict[str, set[int]] = {}
    for d in data.get("duraciones") or []:
        c_d = str(d.get("categoria") or "").strip()
        n_d = str(d.get("nombre") or "").strip()
        val = d.get("duracion_min")
        if c_d and n_d and isinstance(val, int) and val > 0:
            duraciones[(c_d.lower(), n_d.lower())] = val
            por_nom.setdefault(n_d.lower(), set()).add(val)
    duraciones_nombre = {k: next(iter(vs)) for k, vs in por_nom.items() if len(vs) == 1}
    return {
        "vocabulario": vocabulario,
        "mapa": mapa,
        "categorias": list(mapa.keys()),
        "nombres": nombres,
        "colores": colores,
        "claves_existencias": claves_ex,
        "duraciones": duraciones,
        "duraciones_nombre": duraciones_nombre,
        "cargado": True,
    }


def duracion_para(categoria: str | None = None, nombre: str | None = None,
                  perfil: dict[str, Any] | None = None) -> int | None:
    """Duración en minutos declarada para el servicio, o None si usa la del día."""
    p = perfil or perfil_actual()
    c = (categoria or "").strip().lower()
    n = (nombre or "").strip().lower()
    if c and n and (c, n) in p["duraciones"]:
        return p["duraciones"][(c, n)]
    if n and n in p["duraciones_nombre"]:
        return p["duraciones_nombre"][n]
    return None


def fijar_perfil(data: dict[str, Any] | None, ttl: float | None = None) -> dict[str, Any]:
    """Fija en memoria el perfil del catálogo (útil en arranque y pruebas)."""
    global _perfil, _expira_en
    _perfil = _normalizar_perfil(data) if data is not None else None
    _expira_en = (time.monotonic() + (CACHE_TTL if ttl is None else ttl)) if data is not None else 0.0
    return perfil_actual()


def perfil_actual() -> dict[str, Any]:
    """Perfil en caché, o el de compatibilidad si aún no se consultó el servicio."""
    if "catalogo" not in dominios_activos():
        return _PERFIL_VACIO
    return _perfil if _perfil is not None else _PERFIL_DEFECTO


def usa_claves_vw(perfil: dict[str, Any] | None = None) -> bool:
    """True cuando el vertical habla en términos de modelo/versión."""
    voc = (perfil or perfil_actual())["vocabulario"]
    return (voc["categoria"].strip().lower() == "modelo"
            and voc["nombre"].strip().lower() in ("versión", "version"))


def claves_parametros(perfil: dict[str, Any] | None = None) -> tuple[str, str]:
    """Nombres de parámetros usados en esquemas y filtros: ('modelo','version') o ('categoria','nombre')."""
    return ("modelo", "version") if usa_claves_vw(perfil) else ("categoria", "nombre")


async def cargar_catalogo(forzar: bool = False) -> dict[str, Any]:
    """Obtiene taxonomía y vocabulario desde `catalogo /catalogo` con caché TTL."""
    global _expira_en
    if "catalogo" not in dominios_activos():
        return _PERFIL_VACIO
    ahora = time.monotonic()
    if not forzar and _perfil is not None and ahora < _expira_en:
        return _perfil
    try:
        r = await Cliente.get().get(f"{BASE}/catalogo", timeout=2.5)
        r.raise_for_status()
        return fijar_perfil(r.json())
    except Exception as exc:  # noqa: BLE001
        log.debug("no se pudo refrescar /catalogo (%s); usando perfil en memoria", exc)
        # Reintento corto para no esperar todo el TTL si el servicio acaba de arrancar
        _expira_en = ahora + min(5.0, CACHE_TTL)
        return perfil_actual()


def _propiedad(lista: list[str], descripcion: str) -> dict[str, Any]:
    prop: dict[str, Any] = {"type": "string", "description": descripcion}
    if 0 < len(lista) <= 60:
        prop["enum"] = lista
    return prop


def _schema_buscar() -> dict[str, Any]:
    p = perfil_actual()
    voc = p["vocabulario"]
    k_cat, k_nom = claves_parametros(p)
    props: dict[str, Any] = {
        k_cat: _propiedad(
            p["categorias"],
            f"{voc['categoria'].capitalize()} del catálogo. Si el usuario lo escribe mal, "
            "elige el más parecido de la lista.",
        ),
        k_nom: _propiedad(
            p["nombres"],
            f"{voc['nombre'].capitalize()} del catálogo.",
        ),
    }
    if p["colores"]:
        props["color"] = {"type": "string", "description": "Color en español, p. ej. 'blanco'"}
    if p["claves_existencias"]:
        ej = ", ".join(p["claves_existencias"][:4])
        props["variante"] = {
            "type": "string",
            "description": f"Atributo o variante (claves disponibles: {ej}), p. ej. 'talla:M' o 'anual'",
        }
    props["precio_max"] = {"type": "number", "description": "Precio máximo"}
    return {
        "name": "buscar_catalogo",
        "description": (
            f"Consulta el catálogo y disponibilidad real de {voc['items']}. "
            "Úsala SIEMPRE que pregunten por disponibilidad, existencias, precios "
            "o características. Nunca respondas de memoria."
        ),
        "parameters": {"type": "object", "properties": props, "required": []},
    }


def _schema_ficha() -> dict[str, Any]:
    p = perfil_actual()
    voc = p["vocabulario"]
    k_cat, k_nom = claves_parametros(p)
    return {
        "name": "ficha_item",
        "description": (
            f"Detalle de {voc['item']} o {voc['nombre']}: descripción, atributos, "
            "duración y rango de precios. Úsala cuando pregunten qué incluye o en "
            "qué se diferencian las opciones."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                k_cat: _propiedad(p["categorias"], f"{voc['categoria'].capitalize()} del catálogo."),
                k_nom: _propiedad(p["nombres"], f"{voc['nombre'].capitalize()} del catálogo."),
            },
            "required": [k_cat],
        },
    }


@herramienta("buscar_catalogo", "catalogo", _schema_buscar(), schema_fn=_schema_buscar)
async def buscar_catalogo(categoria=None, nombre=None, modelo=None, version=None,
                          color=None, variante=None, precio_max=None):
    cat = categoria if categoria is not None else modelo
    nom = nombre if nombre is not None else version
    params = {k: v for k, v in
              {"categoria": cat, "nombre": nom, "color": color, "variante": variante,
               "precio_max": precio_max}.items() if v is not None}
    return await pedir("GET", f"{BASE}/items", params=params)


@herramienta("ficha_item", "catalogo", _schema_ficha(), schema_fn=_schema_ficha)
async def ficha_item(categoria=None, nombre=None, modelo=None, version=None):
    cat = categoria if categoria is not None else modelo
    nom = nombre if nombre is not None else version
    params: dict[str, Any] = {}
    if cat is not None:
        params["categoria"] = cat
    if nom is not None:
        params["nombre"] = nom
    return await pedir("GET", f"{BASE}/ficha", params=params)

"""Herramientas del dominio catálogo (Fases 14 y 19)."""
import os

from .registry import herramienta, pedir

BASE = os.getenv("CATALOGO_URL", "http://catalogo:8090")

MODELOS = ["Polo", "Jetta", "Tera", "Taos", "Tiguan", "Touareg"]
VERSIONES = ["Trendline", "Comfortline", "Highline"]


@herramienta("buscar_catalogo", "catalogo", {
    "name": "buscar_catalogo",
    "description": (
        "Consulta el inventario real de la agencia. Úsala SIEMPRE que pregunten por "
        "disponibilidad, existencias, precios o colores — también cuando pregunten "
        "CUÁNTOS o CUÁNTAS unidades hay: esa pregunta también se contesta "
        "consultando. Nunca respondas de memoria."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "modelo": {"type": "string", "enum": MODELOS,
                       "description": "Modelo Volkswagen. Si el usuario lo escribe mal, "
                                      "elige el más parecido de la lista."},
            "version": {"type": "string", "enum": VERSIONES},
            "color": {"type": "string", "description": "Color en español, p. ej. 'blanco'"},
            "precio_max": {"type": "number", "description": "Precio máximo en pesos"},
        },
        "required": [],
    },
})
async def buscar_catalogo(modelo=None, version=None, color=None, precio_max=None):
    # El servicio habla en generico (categoria/nombre); la herramienta sigue
    # hablando el idioma del negocio, que es lo que entiende el modelo.
    params = {k: v for k, v in
              {"categoria": modelo, "nombre": version, "color": color,
               "precio_max": precio_max}.items() if v is not None}
    return await pedir("GET", f"{BASE}/items", params=params)


@herramienta("ficha_item", "catalogo", {
    "name": "ficha_item",
    "description": ("Detalle de una versión concreta: equipamiento, motor, transmisión y "
                    "rango de precios. Úsala cuando pregunten qué trae o en qué se "
                    "diferencian las versiones."),
    "parameters": {
        "type": "object",
        "properties": {
            "modelo": {"type": "string", "enum": MODELOS},
            "version": {"type": "string", "enum": VERSIONES},
        },
        "required": ["modelo"],
    },
})
async def ficha_item(modelo, version=None):
    params = {"categoria": modelo}
    if version:
        params["nombre"] = version
    return await pedir("GET", f"{BASE}/ficha", params=params)

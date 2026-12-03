"""Herramientas del dominio políticas / RAG (Fase 16)."""
import os

from .registry import herramienta, pedir

BASE = os.getenv("POLICIES_URL", "http://policies:8092")


@herramienta("consultar_politica", "politicas", {
    "name": "consultar_politica",
    "description": (
        "Busca en los documentos y políticas oficiales del negocio: condiciones, garantías, "
        "pagos, devoluciones, seguros, horarios, preparación o entregas. Úsala para cualquier "
        "pregunta sobre reglas o funcionamiento. Si devuelve una lista vacía, di que no tienes "
        "esa información — NO la inventes."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "pregunta": {"type": "string",
                         "description": "La pregunta del usuario, tal cual la hizo"},
        },
        "required": ["pregunta"],
    },
})
async def consultar_politica(pregunta):
    return await pedir("POST", f"{BASE}/buscar", json={"pregunta": pregunta})

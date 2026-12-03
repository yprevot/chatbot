"""Herramientas del dominio leads (captura de prospectos sin cita para B2B/SaaS)."""
from typing import Any, Awaitable, Callable

from .registry import herramienta

# El escritor se inyecta desde orchestrator/app.py porque `chat_leads` vive en la
# base propia del orquestador (no abre conexión a otro dominio).
_guardar_lead: Callable[..., Awaitable[dict[str, Any]]] | None = None


def configurar_escritor(fn: Callable[..., Awaitable[dict[str, Any]]] | None) -> None:
    global _guardar_lead
    _guardar_lead = fn


@herramienta("registrar_contacto", "leads", {
    "name": "registrar_contacto",
    "description": (
        "Registra los datos de contacto de una persona interesada para que el equipo "
        "comercial se comunique con ella. NO la llames hasta que el usuario te haya "
        "dado explícitamente su nombre y un teléfono o correo electrónico."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "nombre": {"type": "string", "description": "Nombre de la persona"},
            "contacto": {"type": "string", "description": "Teléfono o correo electrónico dicho por el usuario"},
            "interes": {"type": "string", "description": "Plan, producto o servicio de interés, si lo mencionó"},
            "notas": {"type": "string", "description": "Contexto breve o tamaño de empresa, si lo dijo"},
        },
        "required": ["nombre", "contacto"],
    },
})
async def registrar_contacto(nombre: str, contacto: str, interes: str | None = None,
                             notas: str | None = None, _sesion: str | None = None) -> dict[str, Any]:
    if _guardar_lead is None:
        return {"error": "servicio_no_disponible",
                "detalle": "el registro de prospectos no está disponible"}
    return await _guardar_lead(
        nombre=str(nombre).strip(),
        contacto=str(contacto).strip(),
        interes=str(interes).strip() if interes else None,
        notas=str(notas).strip() if notas else None,
        session_id=_sesion,
    )

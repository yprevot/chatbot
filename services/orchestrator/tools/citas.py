"""Herramientas del dominio citas (Fase 15)."""
import os

from . import catalogo as _catalogo
from .registry import herramienta, pedir

BASE = os.getenv("APPOINTMENTS_URL", "http://appointments:8091")


def _schema_crear_cita() -> dict:
    p = _catalogo.perfil_actual()
    voc = p["vocabulario"]
    vw = _catalogo.usa_claves_vw(p)
    k_cat = "modelo" if vw else "categoria"
    # 'nombre' ya es el nombre del cliente: en verticales genericos el detalle del
    # catalogo viaja en 'item' para no colisionar.
    k_item = "version" if vw else "item"
    return {
        "name": "crear_cita",
        "description": (
            "Agenda una cita. NO la llames hasta que el usuario haya confirmado explícitamente "
            "la hora exacta y te haya dado su nombre y teléfono. Devuelve un código que el "
            "usuario necesitará para cancelar o reagendar."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "nombre": {"type": "string"},
                "telefono": {"type": "string"},
                "inicio": {"type": "string",
                           "description": "Momento exacto en ISO 8601, p. ej. 2026-09-11T10:00"},
                k_cat: {"type": "string", "description": f"{voc['categoria'].capitalize()} de interés, si lo dijo"},
                k_item: {"type": "string", "description": f"{voc['nombre'].capitalize()} de interés, si lo dijo"},
                "personas": {"type": "integer", "description": "Número de personas o comensales, si aplica"},
                "notas": {"type": "string", "description": "Preferencia o detalle adicional breve, si lo indicó"},
            },
            "required": ["nombre", "telefono", "inicio"],
        },
    }


@herramienta("consultar_disponibilidad", "citas", {
    "name": "consultar_disponibilidad",
    "description": (
        "Huecos libres para una cita. LLÁMALA SIN ARGUMENTOS para obtener los próximos "
        "horarios disponibles: no necesitas preguntarle la fecha al usuario primero. "
        "Usa 'desde' solo si el usuario ya dijo un día concreto. Devuelve opciones que "
        "se le muestran como botones."),
    "parameters": {
        "type": "object",
        "properties": {
            "desde": {"type": "string",
                      "description": "Fecha inicial en formato AAAA-MM-DD. Si el usuario "
                                     "dice 'mañana' o 'el jueves', conviértelo tú."},
            "dias": {"type": "integer", "description": "Cuántos días mirar (1-14)"},
            "hora": {"type": "string", "description": "Hora exacta HH:MM cuando el usuario la pide"},
            "duracion_min": {"type": "integer", "description": "Duración en minutos si el servicio la especifica"},
        },
        "required": [],
    },
})
async def consultar_disponibilidad(desde=None, dias=None, hora=None, duracion_min=None):
    params = {k: v for k, v in
              {"desde": desde, "dias": dias, "hora": hora,
               "duracion_min": duracion_min}.items() if v is not None}
    return await pedir("GET", f"{BASE}/disponibilidad", params=params)


@herramienta("crear_cita", "citas", _schema_crear_cita(), schema_fn=_schema_crear_cita)
async def crear_cita(nombre, telefono, inicio, modelo=None, version=None,
                     categoria=None, item=None, duracion_min=None,
                     personas=None, notas=None, _sesion=None):
    cat = modelo if modelo is not None else categoria
    nom = version if version is not None else item
    dur = duracion_min if duracion_min is not None else _catalogo.duracion_para(cat, nom)
    cuerpo: dict = {"nombre": nombre, "telefono": telefono, "inicio": inicio,
                    "modelo": cat, "version": nom, "session_id": _sesion}
    if dur is not None:
        cuerpo["duracion_min"] = int(dur)
    if personas is not None:
        cuerpo["personas"] = int(personas)
    if notas:
        cuerpo["notas"] = str(notas)[:300]
    # Idempotencia: si el modelo reintenta, no se crean dos citas.
    clave = f"{_sesion}:{inicio}:{telefono}"
    return await pedir("POST", f"{BASE}/citas", json=cuerpo,
                       headers={"Idempotency-Key": clave})


@herramienta("gestionar_cita", "citas", {
    "name": "gestionar_cita",
    "description": (
        "Consulta, cancela o mueve una cita YA existente. Requiere el código que se le "
        "dio al usuario al agendar. Usa accion='consultar' para ver los datos, "
        "'cancelar' para anularla y 'reagendar' (con nuevo_inicio) para moverla."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "codigo": {"type": "string", "description": "Código de 6 caracteres"},
            "accion": {"type": "string", "enum": ["consultar", "cancelar", "reagendar"]},
            "nuevo_inicio": {"type": "string",
                             "description": "Solo para reagendar. ISO 8601, p. ej. "
                                            "2026-09-11T10:00"},
            "motivo": {"type": "string", "description": "Solo para cancelar"},
        },
        "required": ["codigo", "accion"],
    },
})
async def gestionar_cita(codigo, accion, nuevo_inicio=None, motivo=None, _sesion=None):
    """
    Tres operaciones en una herramienta a proposito: con 8 herramientas sueltas,
    qwen2.5:7b empezaba a escribir la llamada como TEXTO en vez de emitirla.
    Menos herramientas y mas romas es lo que aguanta un modelo pequeño.
    """
    codigo = str(codigo).strip().upper()
    if accion == "consultar":
        return await pedir("GET", f"{BASE}/citas/{codigo}", params={"session_id": _sesion})
    if accion == "cancelar":
        return await pedir("POST", f"{BASE}/citas/{codigo}/cancelar",
                           json={"motivo": motivo, "session_id": _sesion})
    if accion == "reagendar":
        if not nuevo_inicio:
            return {"error": "falta_horario",
                    "detalle": "Para reagendar necesito el nuevo horario."}
        return await pedir("PATCH", f"{BASE}/citas/{codigo}",
                           json={"nuevo_inicio": nuevo_inicio, "session_id": _sesion})
    return {"error": "accion_invalida", "detalle": accion}

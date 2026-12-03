"""Registro y despacho de herramientas."""
import asyncio
import json
import logging
import os
import time
from typing import Any, Callable, Awaitable

import httpx

log = logging.getLogger("orchestrator.tools")

TIMEOUT = float(os.getenv("TOOLS_TIMEOUT", "10"))

# nombre -> {"dominio", "schema", "handler"}
REGISTRY: dict[str, dict[str, Any]] = {}


def herramienta(nombre: str, dominio: str, schema: dict,
                schema_fn: Callable[[], dict] | None = None):
    """Decorador que registra una herramienta y a qué dominio pertenece."""
    def deco(fn: Callable[..., Awaitable[Any]]):
        REGISTRY[nombre] = {"dominio": dominio, "schema": schema,
                            "schema_fn": schema_fn, "handler": fn}
        return fn
    return deco


_ALIAS_DOMINIO = {"policies": "politicas", "appointments": "citas"}


def dominios_activos() -> set[str]:
    """
    Lee TOOLS_ENABLED en cada llamada, no al importar: así se puede apagar un
    dominio y ver la degradación sin reconstruir la imagen.
    """
    raw = os.getenv("TOOLS_ENABLED", "")
    salida = set()
    for d in raw.split(","):
        nombre = d.strip().lower()
        if nombre:
            salida.add(_ALIAS_DOMINIO.get(nombre, nombre))
    return salida


def esquemas_para(dominios: set[str] | None = None) -> list[dict]:
    """Los esquemas que se le ofrecen al modelo, filtrados por dominio activo."""
    activos = dominios if dominios is not None else dominios_activos()
    salida = []
    for t in REGISTRY.values():
        if t["dominio"] not in activos:
            continue
        sch = t["schema_fn"]() if t.get("schema_fn") else t["schema"]
        salida.append({"type": "function", "function": sch})
    return salida


# Valores que un modelo emite cuando QUIERE decir "sin valor" pero no omite el
# campo. Verificado en produccion: pidiendo un Tiguan Highline mando
# {"color": "null"} —la cadena, no el nulo de JSON— y el filtro dejo la busqueda
# en cero unidades. El bot dijo "no tenemos" teniendo cuatro.
_VACIOS = {"null", "none", "nil", "undefined", "n/a", "na", "nan", "-", ""}


def limpiar_argumentos(argumentos: dict) -> dict:
    """
    Quita los parametros que el modelo relleno con un centinela textual.

    No se puede confiar en lo que el modelo pone en los argumentos, igual que no se
    puede confiar en que respete el enum. Se filtra aqui, en el despacho, para que
    valga para TODAS las herramientas y para las que se añadan despues.
    """
    limpio = {}
    for k, v in argumentos.items():
        if v is None:
            continue
        if isinstance(v, str) and v.strip().lower() in _VACIOS:
            continue
        limpio[k] = v
    return limpio


async def ejecutar(nombre: str, argumentos: dict) -> tuple[dict, str]:
    """
    Ejecuta una herramienta. Devuelve (resultado, estado).

    NUNCA lanza. Un dominio caído tiene que degradar la conversación, no tumbar
    la petición: el modelo recibe el error como dato y se lo explica al usuario.
    """
    tool = REGISTRY.get(nombre)
    if tool is None:
        return {"error": "herramienta_desconocida", "detalle": nombre}, "desconocida"
    if tool["dominio"] not in dominios_activos():
        return {"error": "dominio_desactivado", "detalle": tool["dominio"]}, "desactivada"

    argumentos = limpiar_argumentos(argumentos)
    try:
        return await asyncio.wait_for(tool["handler"](**argumentos), timeout=TIMEOUT), "ok"
    except asyncio.TimeoutError:
        log.warning("herramienta %s superó %ss", nombre, TIMEOUT)
        return {"error": "sin_respuesta",
                "detalle": f"el servicio de {tool['dominio']} no respondió a tiempo"}, "timeout"
    except httpx.HTTPStatusError as exc:
        cuerpo = exc.response.text[:300]
        log.warning("herramienta %s -> %s: %s", nombre, exc.response.status_code, cuerpo)
        # Un 4xx del dominio suele ser información útil para el modelo
        # (p. ej. "ese hueco ya está ocupado"), así que se le pasa tal cual.
        try:
            detalle = exc.response.json()
        except Exception:  # noqa: BLE001
            detalle = {"mensaje": cuerpo}
        return {"error": "rechazado", "estado": exc.response.status_code,
                "detalle": detalle}, f"http_{exc.response.status_code}"
    except (httpx.ConnectError, httpx.ReadError, httpx.RemoteProtocolError) as exc:
        log.warning("herramienta %s no alcanzable: %s", nombre, exc)
        return {"error": "servicio_no_disponible",
                "detalle": f"el servicio de {tool['dominio']} no está disponible"}, "caido"
    except TypeError as exc:
        # El modelo inventó un argumento o se dejó uno obligatorio.
        log.warning("argumentos inválidos para %s: %s", nombre, exc)
        return {"error": "argumentos_invalidos", "detalle": str(exc)}, "args"
    except Exception as exc:  # noqa: BLE001
        log.exception("fallo inesperado en %s", nombre)
        return {"error": "fallo_interno", "detalle": str(exc)[:200]}, "error"


class Cliente:
    """Cliente HTTP compartido por los handlers. Uno por proceso."""
    _c: httpx.AsyncClient | None = None

    @classmethod
    def get(cls) -> httpx.AsyncClient:
        if cls._c is None:
            cls._c = httpx.AsyncClient(timeout=TIMEOUT)
        return cls._c

    @classmethod
    async def cerrar(cls):
        if cls._c is not None:
            await cls._c.aclose()
            cls._c = None


async def pedir(metodo: str, url: str, **kw) -> dict:
    """GET/POST a un servicio de dominio, devolviendo el JSON o lanzando."""
    r = await Cliente.get().request(metodo, url, **kw)
    r.raise_for_status()
    return r.json() if r.content else {}

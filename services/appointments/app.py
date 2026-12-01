"""
Servicio de citas (Fase 15).

Tres cosas no negociables aqui:

  1. El doble-booking lo impide la BASE (restriccion de exclusion), no este codigo.
     Con dos peticiones simultaneas, comprobar antes de escribir tiene una ventana
     de carrera que solo la base puede cerrar.
  2. Toda escritura es IDEMPOTENTE: el modelo puede reintentar, la persona no puede
     acabar con dos citas.
  3. Cancelar y reagendar exigen el codigo de la cita. No hay autenticacion de
     usuario final en este stack (ver S12 de docs/SECURITY.md), asi que el codigo
     es lo unico que impide cancelar la cita de otro.
"""
import logging
import os
import secrets
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, time as dtime
from zoneinfo import ZoneInfo

import psycopg
from fastapi import FastAPI, Header, Query
from fastapi.responses import JSONResponse
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, Field

log = logging.getLogger("appointments")
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"),
                    format='{"lvl":"%(levelname)s","msg":"%(message)s"}')

DATABASE_URL = os.environ["DATABASE_URL"]
TZ = ZoneInfo(os.getenv("TZ", "America/Mexico_City"))
MAX_DIAS = int(os.getenv("MAX_DIAS_VISTA", "14"))
ALFABETO = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"   # sin I, O, 0, 1: se dictan por telefono

pool: AsyncConnectionPool | None = None


@asynccontextmanager
async def lifespan(_: FastAPI):
    global pool
    pool = AsyncConnectionPool(DATABASE_URL, min_size=1, max_size=8, open=False,
                               check=AsyncConnectionPool.check_connection,
                               kwargs={"row_factory": dict_row})
    await pool.open()
    log.info("citas listo")
    yield
    await pool.close()


app = FastAPI(title="Citas", lifespan=lifespan, docs_url=None, redoc_url=None)


def err(status: int, code: str, mensaje: str, **extra) -> JSONResponse:
    return JSONResponse(status_code=status,
                        content={"error": {"code": code, "message": mensaje, **extra}})


def codigo_nuevo() -> str:
    return "".join(secrets.choice(ALFABETO) for _ in range(6))


DIAS = ["domingo", "lunes", "martes", "miércoles", "jueves", "viernes", "sábado"]
MESES = ["", "ene", "feb", "mar", "abr", "may", "jun",
         "jul", "ago", "sep", "oct", "nov", "dic"]


def etiqueta(dt: datetime) -> str:
    """'jueves 11 sep, 10:00' — legible al leerlo en voz alta."""
    return f"{DIAS[int(dt.strftime('%w'))]} {dt.day} {MESES[dt.month]}, {dt:%H:%M}"


# Solo el NOMBRE de la base, sin credenciales: lo consume la prueba que verifica
# que el banco de pruebas no esta apuntando a la agenda real. Un aislamiento que
# nadie comprueba se deshace en el primer refactor sin que salte nada.
BASE = DATABASE_URL.rsplit("/", 1)[-1].split("?")[0]


@app.get("/healthz")
async def healthz():
    return {"status": "ok", "base": BASE}


async def _huecos(desde: date, dias: int) -> list[dict]:
    """
    Calcula los huecos libres: configuracion menos citas activas.
    No se almacenan slots; se derivan. Cambiar el horario cambia la respuesta
    inmediatamente, sin regenerar nada.
    """
    hasta = desde + timedelta(days=dias)
    ahora = datetime.now(TZ)

    async with pool.connection() as conn:
        cur = await conn.execute("SELECT * FROM horario_config")
        cfg = {r["dia_semana"]: r for r in await cur.fetchall()}
        cur = await conn.execute(
            "SELECT * FROM excepciones WHERE fecha >= %s AND fecha < %s", (desde, hasta))
        exc = {r["fecha"]: r for r in await cur.fetchall()}
        cur = await conn.execute(
            """SELECT inicio, asesor FROM citas
               WHERE estado = 'activa' AND inicio >= %s AND inicio < %s""",
            (desde, hasta))
        ocupados: dict[datetime, set[int]] = {}
        for r in await cur.fetchall():
            ocupados.setdefault(r["inicio"].astimezone(TZ), set()).add(r["asesor"])

    huecos = []
    for n in range(dias):
        d = desde + timedelta(days=n)
        c = cfg.get(int(d.strftime("%w")))
        if not c or not c["abierto"]:
            continue
        apertura, cierre, asesores = c["apertura"], c["cierre"], c["asesores"]
        if (e := exc.get(d)):
            if e["cerrado"]:
                continue
            apertura = e["apertura"] or apertura
            cierre = e["cierre"] or cierre
        if asesores < 1:
            continue

        t = datetime.combine(d, apertura, tzinfo=TZ)
        limite = datetime.combine(d, cierre, tzinfo=TZ)
        paso = timedelta(minutes=c["duracion_min"])
        while t + paso <= limite:
            if t > ahora:                       # nunca se ofrece el pasado
                libres = asesores - len(ocupados.get(t, set()))
                if libres > 0:
                    huecos.append({"inicio": t.isoformat(), "label": etiqueta(t),
                                   "libres": libres})
            t += paso
    return huecos


@app.get("/disponibilidad")
async def disponibilidad(desde: str | None = None, dias: int = Query(7, ge=1, le=14),
                         detalle: bool = False, hora: str | None = None):
    try:
        d0 = date.fromisoformat(desde) if desde else datetime.now(TZ).date()
    except ValueError:
        return err(400, "fecha_invalida", f"'{desde}' no es una fecha AAAA-MM-DD.")
    if d0 < datetime.now(TZ).date():
        return {"huecos": [], "respuesta_sugerida": "Esa fecha ya pasó. ¿Qué fecha futura prefieres?"}

    if hora:
        try:
            hora_pedida = dtime.fromisoformat(hora)
            if len(hora) != 5:
                raise ValueError
        except ValueError:
            return err(400, "hora_invalida", "La hora debe ser válida, en formato HH:MM.")
    huecos = await _huecos(d0, min(dias, MAX_DIAS))
    if hora:
        huecos = [h for h in huecos if datetime.fromisoformat(h["inicio"]).time() == hora_pedida]
    if not huecos:
        frase = "No hay huecos libres en la fecha y hora solicitadas. ¿Quieres consultar otra opción?"
        return {"huecos": [], "respuesta_sugerida": frase, "nota": frase}

    # Se ofrecen pocos: una lista de 60 opciones no ayuda a nadie a decidir.
    top = huecos[:8]
    # Deliberadamente MINIMO. Cada dato concreto que se deje aqui (cuantos hay, el
    # primero, el ultimo) el modelo lo enumera en el texto y el usuario acaba
    # viendolo dos veces: como parrafo y como botones.
    salida = {
        "hay_huecos": True,
        "respuesta_sugerida": "Estos son los horarios que tengo libres:",
        "nota": ("Los horarios ya se le muestran al usuario como botones pulsables "
                 "debajo de tu mensaje. Tu respuesta debe ser EXACTAMENTE la frase de "
                 "'respuesta_sugerida', sin añadir ninguna fecha ni hora ni lista. "
                 "Después espera a que elija uno."),
        # Solo para el widget: el orquestador quita este campo antes de dárselo al
        # modelo, precisamente para que no pueda enumerarlos.
        "ui": {"type": "slots",
               "titulo": "Elige el que mejor te venga",
               "opciones": [{"id": h["inicio"], "label": h["label"], "valor": h["inicio"]}
                            for h in top]},
    }
    # La lista completa solo con detalle=1 (pruebas y uso interno). Igual que el
    # conteo del inventario: si el dato no esta, el modelo no puede enumerarlo.
    if detalle:
        salida["huecos"] = top
    return salida


class NuevaCita(BaseModel):
    nombre: str = Field(min_length=2, max_length=120)
    telefono: str = Field(min_length=7, max_length=25)
    inicio: str
    modelo: str | None = None
    version: str | None = None
    session_id: str | None = None


async def _valida_hueco(conn, inicio: datetime) -> tuple[bool, int, timedelta]:
    """¿Cae el momento dentro del horario y queda asesor libre?"""
    d = inicio.date()
    cur = await conn.execute("SELECT * FROM horario_config WHERE dia_semana = %s",
                             (int(inicio.strftime("%w")),))
    c = await cur.fetchone()
    if not c or not c["abierto"]:
        return False, 0, timedelta()
    apertura, cierre, asesores = c["apertura"], c["cierre"], c["asesores"]

    cur = await conn.execute("SELECT * FROM excepciones WHERE fecha = %s", (d,))
    if (e := await cur.fetchone()):
        if e["cerrado"]:
            return False, 0, timedelta()
        apertura = e["apertura"] or apertura
        cierre = e["cierre"] or cierre

    dur = timedelta(minutes=c["duracion_min"])
    if not (apertura <= inicio.timetz().replace(tzinfo=None) < cierre):
        return False, 0, dur
    if (inicio + dur).time() > cierre and (inicio + dur).time() != dtime(0, 0):
        return False, 0, dur
    return True, asesores, dur


@app.post("/citas")
async def crear(cita: NuevaCita, idempotency_key: str | None = Header(None)):
    try:
        inicio = datetime.fromisoformat(cita.inicio)
    except ValueError:
        return err(400, "fecha_invalida",
                   f"'{cita.inicio}' no es un momento válido. Usa AAAA-MM-DDTHH:MM.")
    inicio = inicio.replace(tzinfo=TZ) if inicio.tzinfo is None else inicio.astimezone(TZ)

    if inicio <= datetime.now(TZ):
        return err(400, "en_el_pasado", "Esa hora ya pasó. Elige un horario futuro.")

    async with pool.connection() as conn:
        # Idempotencia: mismo reintento -> misma cita, no una segunda.
        if idempotency_key:
            cur = await conn.execute(
                "SELECT codigo, inicio FROM citas WHERE idem_key = %s", (idempotency_key,))
            if (ya := await cur.fetchone()):
                return {"codigo": ya["codigo"], "inicio": ya["inicio"].isoformat(),
                        "repetida": True,
                        "nota": "Esta cita ya estaba agendada; no se creó una segunda."}

        abierto, asesores, dur = await _valida_hueco(conn, inicio)
        if not abierto:
            return err(409, "fuera_de_horario",
                       "La agencia está cerrada a esa hora. Consulta la disponibilidad.")

        fin = inicio + dur
        # Se prueba asesor por asesor. La restriccion de exclusion es la que
        # decide de verdad: si dos peticiones compiten, una falla aqui.
        for asesor in range(1, asesores + 1):
            codigo = codigo_nuevo()
            try:
                async with conn.transaction():
                    await conn.execute(
                        """INSERT INTO citas (codigo, session_id, nombre, telefono, inicio,
                                              fin, asesor, modelo, version, idem_key)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                        (codigo, cita.session_id, cita.nombre.strip(), cita.telefono.strip(),
                         inicio, fin, asesor, cita.modelo, cita.version, idempotency_key))
                return {"codigo": codigo, "inicio": inicio.isoformat(),
                        "fin": fin.isoformat(), "asesor": asesor,
                        "cuando": etiqueta(inicio),
                        "nota": (f"Cita confirmada para {etiqueta(inicio)}. "
                                 f"El código es {codigo}: hace falta para cancelar o "
                                 f"reagendar, dile al usuario que lo guarde.")}
            except psycopg.errors.ExclusionViolation:
                continue      # ese asesor ya esta ocupado, probar el siguiente
            except psycopg.errors.UniqueViolation:
                continue      # colision de codigo (improbable) o idem_key en carrera

    return err(409, "hueco_ocupado",
               "Ese horario acaba de ocuparse. Ofrécele otro de la lista.")


@app.get("/citas/{codigo}")
async def consultar(codigo: str, session_id: str | None = None):
    async with pool.connection() as conn:
        cur = await conn.execute(
            """SELECT codigo, nombre, inicio, fin, modelo, version, estado, session_id
               FROM citas WHERE codigo = %s""", (codigo.strip().upper(),))
        c = await cur.fetchone()
    if not c:
        return err(404, "no_encontrada", f"No hay ninguna cita con el código {codigo}.")
    if c["session_id"] and session_id and c["session_id"] != session_id:
        # Sin autenticacion real, el codigo es el unico control. No se filtra
        # nada de una cita ajena mas alla de que existe.
        return err(403, "no_autorizado",
                   "Ese código no corresponde a esta conversación.")
    return {"codigo": c["codigo"], "nombre": c["nombre"], "cuando": etiqueta(c["inicio"]),
            "inicio": c["inicio"].isoformat(), "modelo": c["modelo"],
            "version": c["version"], "estado": c["estado"]}


class Reagenda(BaseModel):
    nuevo_inicio: str
    session_id: str | None = None


@app.patch("/citas/{codigo}")
async def reagendar(codigo: str, datos: Reagenda):
    try:
        nuevo = datetime.fromisoformat(datos.nuevo_inicio)
    except ValueError:
        return err(400, "fecha_invalida", f"'{datos.nuevo_inicio}' no es un momento válido.")
    nuevo = nuevo.replace(tzinfo=TZ) if nuevo.tzinfo is None else nuevo.astimezone(TZ)
    if nuevo <= datetime.now(TZ):
        return err(400, "en_el_pasado", "Esa hora ya pasó.")

    cod = codigo.strip().upper()
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT * FROM citas WHERE codigo = %s AND estado = 'activa'", (cod,))
        c = await cur.fetchone()
        if not c:
            return err(404, "no_encontrada",
                       f"No hay ninguna cita activa con el código {codigo}.")
        if c["session_id"] and datos.session_id and c["session_id"] != datos.session_id:
            return err(403, "no_autorizado", "Ese código no corresponde a esta conversación.")

        abierto, asesores, dur = await _valida_hueco(conn, nuevo)
        if not abierto:
            return err(409, "fuera_de_horario", "La agencia está cerrada a esa hora.")

        # El hueco anterior se libera en la MISMA transaccion que ocupa el nuevo:
        # o se mueve entera, o no se mueve.
        for asesor in range(1, asesores + 1):
            try:
                async with conn.transaction():
                    await conn.execute(
                        """UPDATE citas SET inicio = %s, fin = %s, asesor = %s
                           WHERE id = %s""", (nuevo, nuevo + dur, asesor, c["id"]))
                return {"codigo": cod, "inicio": nuevo.isoformat(),
                        "cuando": etiqueta(nuevo), "anterior": etiqueta(c["inicio"]),
                        "nota": f"Cita movida a {etiqueta(nuevo)}. El código sigue siendo {cod}."}
            except psycopg.errors.ExclusionViolation:
                continue
    return err(409, "hueco_ocupado", "Ese horario ya está ocupado. Ofrécele otro.")


class Cancelacion(BaseModel):
    motivo: str | None = None
    session_id: str | None = None


@app.post("/citas/{codigo}/cancelar")
async def cancelar(codigo: str, datos: Cancelacion):
    cod = codigo.strip().upper()
    async with pool.connection() as conn:
        cur = await conn.execute("SELECT * FROM citas WHERE codigo = %s", (cod,))
        c = await cur.fetchone()
        if not c:
            return err(404, "no_encontrada", f"No hay ninguna cita con el código {codigo}.")
        if c["session_id"] and datos.session_id and c["session_id"] != datos.session_id:
            return err(403, "no_autorizado", "Ese código no corresponde a esta conversación.")
        if c["estado"] == "cancelada":
            return {"codigo": cod, "estado": "cancelada",
                    "nota": "Esa cita ya estaba cancelada."}
        await conn.execute(
            "UPDATE citas SET estado = 'cancelada', motivo_cancelacion = %s WHERE id = %s",
            (datos.motivo, c["id"]))
    return {"codigo": cod, "estado": "cancelada",
            "nota": f"Cita del {etiqueta(c['inicio'])} cancelada."}

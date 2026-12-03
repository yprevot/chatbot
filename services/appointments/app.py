"""
Servicio de citas y reservaciones (Fases 15 y 22: duración por servicio y turnos partidos).

Tres cosas no negociables aqui:

  1. El doble-booking lo impide la BASE (restriccion de exclusion GiST sobre el
     rango [inicio, fin) por recurso/asesor), no este codigo.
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
    try:
        async with pool.connection() as conn:
            await conn.execute("ALTER TABLE horario_config ADD COLUMN IF NOT EXISTS apertura_2 TIME")
            await conn.execute("ALTER TABLE horario_config ADD COLUMN IF NOT EXISTS cierre_2 TIME")
            await conn.execute(
                "ALTER TABLE citas ADD COLUMN IF NOT EXISTS personas SMALLINT "
                "CHECK (personas IS NULL OR personas BETWEEN 1 AND 100)")
            await conn.execute("ALTER TABLE citas ADD COLUMN IF NOT EXISTS notas TEXT")
    except Exception as exc:  # noqa: BLE001
        log.warning("no se pudieron aplicar migraciones ligeras de citas: %s", exc)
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


BASE = DATABASE_URL.rsplit("/", 1)[-1].split("?")[0]


@app.get("/healthz")
async def healthz():
    return {"status": "ok", "base": BASE}


def _tramos_dia(c: dict | None, e: dict | None) -> list[tuple[dtime, dtime]]:
    """Devuelve los tramos horarios abiertos [(apertura, cierre), ...] para ese día."""
    if not c or not c["abierto"]:
        return []
    if e:
        if e["cerrado"]:
            return []
        if e["apertura"] and e["cierre"]:
            return [(e["apertura"], e["cierre"])] if e["apertura"] < e["cierre"] else []
    tramos: list[tuple[dtime, dtime]] = []
    if c["apertura"] < c["cierre"]:
        tramos.append((c["apertura"], c["cierre"]))
    ap2, ci2 = c.get("apertura_2"), c.get("cierre_2")
    if ap2 and ci2 and ap2 < ci2:
        tramos.append((ap2, ci2))
    return tramos


async def _huecos(desde: date, dias: int, duracion_override: int | None = None) -> list[dict]:
    """
    Calcula los huecos libres comprobando solapes reales de intervalos [inicio, fin)
    y respetando la duración del servicio cuando se indica (`duracion_override`).
    """
    hasta = desde + timedelta(days=dias)
    ahora = datetime.now(TZ)
    inicio_ventana = datetime.combine(desde, dtime(0, 0), tzinfo=TZ)
    fin_ventana = datetime.combine(hasta, dtime(0, 0), tzinfo=TZ)

    async with pool.connection() as conn:
        cur = await conn.execute("SELECT * FROM horario_config")
        cfg = {r["dia_semana"]: r for r in await cur.fetchall()}
        cur = await conn.execute(
            "SELECT * FROM excepciones WHERE fecha >= %s AND fecha < %s", (desde, hasta))
        exc = {r["fecha"]: r for r in await cur.fetchall()}
        cur = await conn.execute(
            """SELECT inicio, fin, asesor FROM citas
               WHERE estado = 'activa' AND fin > %s AND inicio < %s""",
            (inicio_ventana, fin_ventana))
        reservas = [
            (r["inicio"].astimezone(TZ), r["fin"].astimezone(TZ), r["asesor"])
            for r in await cur.fetchall()
        ]

    huecos = []
    for n in range(dias):
        d = desde + timedelta(days=n)
        c = cfg.get(int(d.strftime("%w")))
        tramos = _tramos_dia(c, exc.get(d))
        if not tramos or not c or c["asesores"] < 1:
            continue
        asesores = c["asesores"]
        dur_min = duracion_override or c["duracion_min"]
        paso = timedelta(minutes=dur_min)

        for apertura, cierre in tramos:
            t = datetime.combine(d, apertura, tzinfo=TZ)
            limite = datetime.combine(d, cierre, tzinfo=TZ)
            while t + paso <= limite:
                if t > ahora:
                    fin_t = t + paso
                    ocupados = {
                        as_id for r_ini, r_fin, as_id in reservas
                        if r_ini < fin_t and r_fin > t
                    }
                    libres = asesores - len(ocupados)
                    if libres > 0:
                        huecos.append({
                            "inicio": t.isoformat(),
                            "fin": fin_t.isoformat(),
                            "duracion_min": dur_min,
                            "label": etiqueta(t),
                            "libres": libres,
                        })
                t += paso
    return huecos


@app.get("/disponibilidad")
async def disponibilidad(desde: str | None = None, dias: int = Query(7, ge=1, le=14),
                         detalle: bool = False, hora: str | None = None,
                         duracion_min: int | None = Query(None, ge=5, le=480)):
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
    huecos = await _huecos(d0, min(dias, MAX_DIAS), duracion_min)
    if hora:
        huecos = [h for h in huecos if datetime.fromisoformat(h["inicio"]).time() == hora_pedida]
    if not huecos:
        frase = "No hay huecos libres en la fecha y hora solicitadas. ¿Quieres consultar otra opción?"
        return {"huecos": [], "respuesta_sugerida": frase, "nota": frase}

    top = huecos[:8]
    salida = {
        "hay_huecos": True,
        "respuesta_sugerida": "Estos son los horarios que tengo libres:",
        "nota": ("Los horarios ya se le muestran al usuario como botones pulsables "
                 "debajo de tu mensaje. Tu respuesta debe ser EXACTAMENTE la frase de "
                 "'respuesta_sugerida', sin añadir ninguna fecha ni hora ni lista. "
                 "Después espera a que elija uno."),
        "ui": {"type": "slots",
               "titulo": "Elige el que mejor te venga",
               "opciones": [{"id": h["inicio"], "label": h["label"], "valor": h["inicio"]}
                            for h in top]},
    }
    if detalle:
        salida["huecos"] = top
    return salida


class NuevaCita(BaseModel):
    nombre: str = Field(min_length=2, max_length=120)
    telefono: str = Field(min_length=7, max_length=25)
    inicio: str
    modelo: str | None = None
    version: str | None = None
    categoria: str | None = None
    servicio: str | None = None
    duracion_min: int | None = Field(default=None, ge=5, le=480)
    personas: int | None = Field(default=None, ge=1, le=100)
    notas: str | None = Field(default=None, max_length=300)
    session_id: str | None = None


async def _valida_hueco(conn, inicio: datetime,
                        duracion_override: int | None = None) -> tuple[bool, int, timedelta]:
    """¿Cae [inicio, inicio + dur] dentro de algún tramo abierto del día?"""
    d = inicio.date()
    cur = await conn.execute("SELECT * FROM horario_config WHERE dia_semana = %s",
                             (int(inicio.strftime("%w")),))
    c = await cur.fetchone()
    if not c or not c["abierto"] or c["asesores"] < 1:
        return False, 0, timedelta()

    cur = await conn.execute("SELECT * FROM excepciones WHERE fecha = %s", (d,))
    e = await cur.fetchone()
    tramos = _tramos_dia(c, e)
    if not tramos:
        return False, 0, timedelta()

    dur = timedelta(minutes=duracion_override or c["duracion_min"])
    fin = inicio + dur
    for ap, ci in tramos:
        t_ap = datetime.combine(d, ap, tzinfo=TZ)
        t_ci = datetime.combine(d, ci, tzinfo=TZ)
        if t_ap <= inicio and fin <= t_ci:
            return True, c["asesores"], dur
    return False, 0, dur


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

    cat = cita.modelo if cita.modelo is not None else cita.categoria
    nom = cita.version if cita.version is not None else cita.servicio

    async with pool.connection() as conn:
        if idempotency_key:
            cur = await conn.execute(
                "SELECT codigo, inicio FROM citas WHERE idem_key = %s", (idempotency_key,))
            if (ya := await cur.fetchone()):
                return {"codigo": ya["codigo"], "inicio": ya["inicio"].isoformat(),
                        "repetida": True,
                        "nota": "Esta cita ya estaba agendada; no se creó una segunda."}

        abierto, asesores, dur = await _valida_hueco(conn, inicio, cita.duracion_min)
        if not abierto:
            return err(409, "fuera_de_horario",
                       "Estamos cerrados a esa hora o el servicio excede el horario de cierre. Consulta la disponibilidad.")

        fin = inicio + dur
        for asesor in range(1, asesores + 1):
            codigo = codigo_nuevo()
            try:
                async with conn.transaction():
                    await conn.execute(
                        """INSERT INTO citas (codigo, session_id, nombre, telefono, inicio,
                                              fin, asesor, modelo, version, personas, notas, idem_key)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                        (codigo, cita.session_id, cita.nombre.strip(), cita.telefono.strip(),
                         inicio, fin, asesor, cat, nom, cita.personas,
                         cita.notas.strip() if cita.notas else None, idempotency_key))
                return {"codigo": codigo, "inicio": inicio.isoformat(),
                        "fin": fin.isoformat(),
                        "duracion_min": int(dur.total_seconds() // 60),
                        "asesor": asesor,
                        "cuando": etiqueta(inicio),
                        "nota": (f"Cita confirmada para {etiqueta(inicio)}. "
                                 f"El código es {codigo}: hace falta para cancelar o "
                                 f"reagendar, dile al usuario que lo guarde.")}
            except psycopg.errors.ExclusionViolation:
                continue
            except psycopg.errors.UniqueViolation:
                continue

    return err(409, "hueco_ocupado",
               "Ese horario acaba de ocuparse. Ofrécele otro de la lista.")


@app.get("/citas/{codigo}")
async def consultar(codigo: str, session_id: str | None = None):
    async with pool.connection() as conn:
        cur = await conn.execute(
            """SELECT codigo, nombre, inicio, fin, modelo, version, personas, notas, estado, session_id
               FROM citas WHERE codigo = %s""", (codigo.strip().upper(),))
        c = await cur.fetchone()
    if not c:
        return err(404, "no_encontrada", f"No hay ninguna cita con el código {codigo}.")
    if c["session_id"] and session_id and c["session_id"] != session_id:
        return err(403, "no_autorizado",
                   "Ese código no corresponde a esta conversación.")
    res = {"codigo": c["codigo"], "nombre": c["nombre"], "cuando": etiqueta(c["inicio"]),
           "inicio": c["inicio"].isoformat(), "fin": c["fin"].isoformat(),
           "duracion_min": int((c["fin"] - c["inicio"]).total_seconds() // 60),
           "modelo": c["modelo"], "version": c["version"], "estado": c["estado"]}
    if c.get("personas") is not None:
        res["personas"] = c["personas"]
    if c.get("notas"):
        res["notas"] = c["notas"]
    return res


class Reagenda(BaseModel):
    nuevo_inicio: str
    duracion_min: int | None = Field(default=None, ge=5, le=480)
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

        dur_previa = datos.duracion_min or max(5, int((c["fin"] - c["inicio"]).total_seconds() // 60))
        abierto, asesores, dur = await _valida_hueco(conn, nuevo, dur_previa)
        if not abierto:
            return err(409, "fuera_de_horario", "Estamos cerrados a esa hora.")

        for asesor in range(1, asesores + 1):
            try:
                async with conn.transaction():
                    await conn.execute(
                        """UPDATE citas SET inicio = %s, fin = %s, asesor = %s
                           WHERE id = %s""", (nuevo, nuevo + dur, asesor, c["id"]))
                return {"codigo": cod, "inicio": nuevo.isoformat(),
                        "fin": (nuevo + dur).isoformat(),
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

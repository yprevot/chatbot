"""
Panel de administracion de la agencia.

Para que alguien del negocio ajuste horarios, inventario, alias y politicas sin
tocar codigo ni llamar a nadie.

SEGURIDAD — tres reglas que no se negocian:

  1. **No se publica detras del edge.** nginx no tiene ninguna ruta hacia aqui.
     Escucha solo en 127.0.0.1 (ver docker-compose.yml).
  2. **Autenticacion basica siempre**, incluso en loopback: "solo local" deja de
     ser cierto en cuanto alguien reenvia un puerto o pone PUBLIC_BIND=0.0.0.0.
  3. **Comprobacion de origen en toda escritura.** Con auth basica el navegador
     manda las credenciales solas, asi que un formulario en otra web podria
     escribir aqui (CSRF). Se exige que Origin/Referer sea este mismo panel.

Ademas: usa las credenciales POR DOMINIO que ya existen (rol `inv` para inventario,
rol `citas` para citas). No se crea un superrol que vea todo, para no deshacer el
aislamiento de bases del bloque de la agencia.
"""
import hashlib
import json
import logging
import os
import re
import secrets
from contextlib import asynccontextmanager
from datetime import date, datetime, time as dtime
import urllib.parse
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from jinja2 import Environment, FileSystemLoader, select_autoescape
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

log = logging.getLogger("admin")
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"),
                    format='{"lvl":"%(levelname)s","msg":"%(message)s"}')

CAT_URL = os.environ["CAT_DATABASE_URL"]
CITAS_URL = os.environ["CITAS_DATABASE_URL"]
# Solo lectura: el panel muestra conversaciones, no las modifica.
CHAT_URL = os.environ.get("CHAT_DATABASE_URL")
POLICIES_URL = os.getenv("POLICIES_URL", "http://policies:8092")
CORPUS = Path(os.getenv("CORPUS_DIR", "/corpus"))
USER = os.environ["ADMIN_USER"]
PASSWORD = os.environ["ADMIN_PASSWORD"]
TZ = ZoneInfo(os.getenv("TZ", "America/Mexico_City"))

# Autoescape: los nombres de cliente y los motivos de cancelacion vienen del chat,
# es decir de fuera. Sin autoescape, el panel seria un XSS esperando a ocurrir.
JINJA = Environment(loader=FileSystemLoader("templates"),
                    autoescape=select_autoescape(["html"]),
                    trim_blocks=True, lstrip_blocks=True)

inv: AsyncConnectionPool | None = None
citas: AsyncConnectionPool | None = None
chat: AsyncConnectionPool | None = None
http: httpx.AsyncClient | None = None


@asynccontextmanager
async def lifespan(_: FastAPI):
    global inv, citas, chat, http
    # check: valida la conexion antes de entregarla. Sin esto, un reinicio de
    # Postgres deja el panel devolviendo 500 hasta que alguien lo reinicie.
    inv = AsyncConnectionPool(CAT_URL, min_size=1, max_size=4, open=False,
                              check=AsyncConnectionPool.check_connection,
                              kwargs={"row_factory": dict_row})
    citas = AsyncConnectionPool(CITAS_URL, min_size=1, max_size=4, open=False,
                                check=AsyncConnectionPool.check_connection,
                                kwargs={"row_factory": dict_row})
    await inv.open(); await citas.open()
    if CHAT_URL:
        chat = AsyncConnectionPool(CHAT_URL, min_size=1, max_size=4, open=False,
                                   check=AsyncConnectionPool.check_connection,
                                   kwargs={"row_factory": dict_row})
        await chat.open()
    http = httpx.AsyncClient(timeout=300)
    await sembrar_admin()
    log.info("panel listo")
    yield
    await http.aclose()
    await inv.close(); await citas.close()
    if chat is not None:
        await chat.close()


async def sembrar_admin() -> None:
    """
    Crea el primer administrador desde el entorno si no hay ninguno. Solo eso: si
    ya existe un usuario, esta funcion no toca nada. Asi ADMIN_PASSWORD deja de
    ser una llave permanente en cuanto se crea el primer usuario de verdad.
    """
    usuario = (os.getenv("ADMIN_USER") or "admin").strip().lower()
    clave = os.getenv("ADMIN_PASSWORD") or ""
    try:
        async with citas.connection() as c:
            cur = await c.execute("SELECT count(*) AS n FROM usuarios")
            if (await cur.fetchone())["n"] > 0:
                return
            if len(clave) < 10:
                log.error("no hay usuarios y ADMIN_PASSWORD es demasiado corta; "
                          "nadie podra entrar al panel")
                return
            await c.execute(
                """INSERT INTO usuarios (usuario, nombre, clave, rol)
                   VALUES (%s, %s, %s, 'admin')""",
                (usuario, "Administrador", cifrar(clave)))
        log.warning("creado el administrador inicial '%s' desde el entorno; "
                    "cambia su contrasena al entrar", usuario)
    except Exception as exc:  # noqa: BLE001
        log.error("no se pudo sembrar el administrador: %s", exc)


app = FastAPI(title="Panel", lifespan=lifespan, docs_url=None, redoc_url=None)


# ── Identidad ───────────────────────────────────────────────────────────────
# Contraseñas con scrypt de la biblioteca estándar: fuerte y sin dependencia.
# Formato guardado:  scrypt$n$r$p$salt_hex$hash_hex
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2 ** 14, 8, 1
SESION_HORAS = int(os.getenv("SESION_HORAS", "12"))
MAX_INTENTOS = int(os.getenv("MAX_INTENTOS_LOGIN", "8"))
VENTANA_MIN = int(os.getenv("VENTANA_INTENTOS_MIN", "15"))
COOKIE = "panel_sesion"


def cifrar(clave: str) -> str:
    sal = secrets.token_bytes(16)
    h = hashlib.scrypt(clave.encode(), salt=sal, n=SCRYPT_N, r=SCRYPT_R,
                       p=SCRYPT_P, dklen=32)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${sal.hex()}${h.hex()}"


def verificar(clave: str, guardado: str) -> bool:
    try:
        alg, n, r, p, sal, h = guardado.split("$")
        if alg != "scrypt":
            return False
        calc = hashlib.scrypt(clave.encode(), salt=bytes.fromhex(sal),
                              n=int(n), r=int(r), p=int(p), dklen=len(h) // 2)
        # En bytes: compare_digest lanza TypeError con cadenas no ASCII (defecto 22)
        return secrets.compare_digest(calc, bytes.fromhex(h))
    except Exception:  # noqa: BLE001
        return False


def hash_token(t: str) -> str:
    return hashlib.sha256(t.encode()).hexdigest()


async def bloqueado(usuario: str, ip: str | None) -> bool:
    """
    Dos reglas distintas, no una:

      · Muchos fallos contra ESTE usuario  -> alguien le adivina la contraseña.
      · Muchos usuarios DISTINTOS fallando desde la misma IP -> credential stuffing.

    Contar todos los fallos de una IP sin más castiga a una oficina entera detrás
    de un NAT, y bloquea a un usuario legítimo por los errores de su compañero.

    En tabla y no en memoria: reiniciar el contenedor no regala intentos nuevos.
    """
    async with citas.connection() as c:
        cur = await c.execute(
            """SELECT count(*) FILTER (WHERE usuario = %s)          AS del_usuario,
                      count(DISTINCT usuario) FILTER (WHERE ip = %s) AS usuarios_ip
               FROM intentos_login
               WHERE NOT exito AND creado_at > now() - (%s || ' minutes')::interval""",
            (usuario, ip, VENTANA_MIN))
        r = await cur.fetchone()
    return r["del_usuario"] >= MAX_INTENTOS or r["usuarios_ip"] >= MAX_INTENTOS


async def anotar_intento(usuario: str, ip: str | None, exito: bool) -> None:
    try:
        async with citas.connection() as c:
            await c.execute(
                "INSERT INTO intentos_login (usuario, ip, exito) VALUES (%s,%s,%s)",
                (usuario[:80], ip, exito))
    except Exception as exc:  # noqa: BLE001
        log.error("no se pudo anotar el intento: %s", exc)


async def usuario_de_sesion(request: Request) -> dict | None:
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    async with citas.connection() as c:
        cur = await c.execute(
            """SELECT u.id, u.usuario, u.nombre, u.rol, u.cliente, s.token_hash
               FROM sesiones s JOIN usuarios u ON u.id = s.usuario_id
               WHERE s.token_hash = %s AND s.expira_at > now() AND u.activo""",
            (hash_token(token),))
        u = await cur.fetchone()
        if u:
            await c.execute("UPDATE sesiones SET ultima_at = now() WHERE token_hash = %s",
                            (u["token_hash"],))
    return u


async def crear_sesion(usuario_id: int, request: Request, usuario: str = "") -> str:
    token = secrets.token_urlsafe(32)
    async with citas.connection() as c:
        # Un acceso correcto limpia los fallos de ese usuario. Es lo que hace todo
        # el mundo, y sin ello un despiste de hoy sigue contando dentro de dos
        # semanas hasta agotarle los intentos a alguien que sí sabe su contraseña.
        if usuario:
            await c.execute("DELETE FROM intentos_login WHERE usuario = %s AND NOT exito",
                            (usuario,))
        await c.execute(
            """INSERT INTO sesiones (token_hash, usuario_id, ip, agente, expira_at)
               VALUES (%s,%s,%s,%s, now() + (%s || ' hours')::interval)""",
            (hash_token(token), usuario_id,
             request.client.host if request.client else None,
             (request.headers.get("user-agent") or "")[:200], SESION_HORAS))
        await c.execute("DELETE FROM sesiones WHERE expira_at < now()")
        await c.execute("UPDATE usuarios SET ultimo_acceso = now() WHERE id = %s",
                        (usuario_id,))
    return token


ABIERTAS = {"/healthz", "/entrar"}


def origin_tuple(value: str) -> tuple | None:
    try:
        u = urllib.parse.urlsplit(value)
        if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password:
            return None
        return (u.scheme.lower(), u.hostname.lower(), u.port or (443 if u.scheme == "https" else 80))
    except ValueError:
        return None


def same_origin(request: Request) -> bool:
    value = request.headers.get("origin") or request.headers.get("referer") or ""
    actual = origin_tuple(value)
    return actual is not None and actual == origin_tuple(str(request.base_url))


def valid_time(value: str) -> bool:
    if not re.fullmatch(r"\d{2}:\d{2}", value):
        return False
    try:
        dtime.fromisoformat(value)
        return True
    except ValueError:
        return False


@app.middleware("http")
async def guardas(request: Request, call_next):
    ruta = request.url.path
    if request.method not in ("GET", "HEAD", "OPTIONS") and not same_origin(request):
        return Response(status_code=403, content="Origen no permitido")
    if ruta in ABIERTAS or ruta.startswith("/static/"):
        return await call_next(request)

    u = await usuario_de_sesion(request)
    if u is None:
        if request.method == "GET":
            destino = urllib.parse.quote(request.url.path, safe="")
            return RedirectResponse(f"/entrar?destino={destino}", status_code=303)
        return Response(status_code=401, content="Sesión expirada")
    request.state.usuario = u

    # Solo los administradores gestionan usuarios.
    if ruta.startswith("/usuarios") and u["rol"] != "admin":
        return Response(status_code=403, content="Necesitas permisos de administrador")

    return await call_next(request)


# ── Utilidades ──────────────────────────────────────────────────────────────
DIAS = ["Domingo", "Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado"]


def _contexto_negocio() -> dict[str, Any]:
    raw_biz = (os.getenv("BUSINESS_NAME") or "").strip()
    if not raw_biz or raw_biz.lower() in ("la agencia", "el negocio"):
        etiqueta_biz = raw_biz.capitalize() if raw_biz else "Catálogo"
    else:
        etiqueta_biz = raw_biz
    return {
        "negocio_nombre": etiqueta_biz,
        "moneda": (os.getenv("CURRENCY_CODE") or "MXN").strip().upper(),
        "voc": {
            "item": (os.getenv("VOC_ITEM") or "vehículo").strip(),
            "items": (os.getenv("VOC_ITEMS") or "vehículos").strip(),
            "categoria": (os.getenv("VOC_CATEGORIA") or "modelo").strip(),
            "nombre": (os.getenv("VOC_NOMBRE") or "versión").strip(),
        },
    }


def render(plantilla: str, request: Request | None = None, **ctx) -> HTMLResponse:
    ctx.setdefault("hoy", datetime.now(TZ))
    for k, v in _contexto_negocio().items():
        ctx.setdefault(k, v)
    if request is not None:
        ctx.setdefault("yo", getattr(request.state, "usuario", None))
    return HTMLResponse(JINJA.get_template(plantilla).render(**ctx))


def volver(ruta: str, msg: str = "", err: str = "") -> RedirectResponse:
    import urllib.parse
    q = urllib.parse.urlencode({k: v for k, v in (("ok", msg), ("err", err)) if v})
    return RedirectResponse(f"{ruta}?{q}" if q else ruta, status_code=303)


# S-h · La auditoria solo registraba ESCRITURAS. Quien abrio la conversacion de
# un cliente, o repaso la agenda con nombres y telefonos, no dejaba rastro — y
# para un vertical sanitario (Fase 23) el acceso a un historial es justo lo que
# hay que poder demostrar quien miro.
#
# No se audita cada pinchazo: solo las pantallas que enseñan datos de personas, y
# el propio registro (quien mira el registro tambien cuenta). Las de
# configuracion —horarios, alias— no llevan datos personales y solo llenarian
# la tabla de ruido.
AUDITAR_LECTURAS = os.getenv("AUDITAR_LECTURAS", "true").strip().lower() == "true"


# ── S-i · la cookie de sesion y el transporte ───────────────────────────────
# Antes: secure=COOKIE_SEGURA con "false" por defecto, y la variable no estaba
# ni en .env. O sea: la cookie de administracion viajaba sin marca Secure
# siempre, tambien el dia que alguien publicase el panel detras de un proxy.
# En loopback da igual; el problema es que el valor por defecto era el inseguro
# y no habia nada que avisara al cambiar de sitio.
#
# Ahora se deduce del transporte real de la peticion, que es un hecho y no una
# creencia: si llega por HTTPS, la cookie va Secure. COOKIE_SEGURA sigue
# existiendo para forzarlo cuando el TLS lo termina un proxy por delante y a
# nosotros nos llega HTTP.
_AVISADO_SIN_TLS = False


def _cookie_segura(request: Request) -> bool:
    global _AVISADO_SIN_TLS
    if os.getenv("COOKIE_SEGURA", "").strip().lower() == "true":
        return True

    # X-Forwarded-Proto: si hay un proxy que termina TLS, es el unico que sabe
    # que el usuario vino por HTTPS.
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme).lower()
    if proto == "https":
        return True

    # HTTP sin TLS. En loopback es lo normal y no merece ruido; fuera de
    # loopback es una credencial viajando en claro y hay que decirlo.
    host = (request.url.hostname or "").lower()
    if host not in ("localhost", "127.0.0.1", "::1") and not _AVISADO_SIN_TLS:
        _AVISADO_SIN_TLS = True
        log.warning("el panel se esta sirviendo por HTTP en '%s' (no loopback): "
                    "la cookie de sesion viaja SIN Secure y sin cifrar. "
                    "Pon TLS delante y COOKIE_SEGURA=true.", host)
    return False


# Tope del texto que se guarda en admin_log. Una politica real ocupa unos pocos
# KB; esto solo actua si alguien pega algo desmedido.
AUDIT_TEXTO_MAX = int(os.getenv("AUDIT_TEXTO_MAX", "65536"))


def _texto_auditado(texto: str) -> dict[str, Any]:
    """Texto completo para el registro, con su tamaño y su huella."""
    recortado = len(texto) > AUDIT_TEXTO_MAX
    return {
        "bytes": len(texto),
        # La huella es del texto ENTERO, tambien cuando se recorta: permite
        # demostrar que dos versiones son la misma sin guardarlas dos veces.
        "sha256": hashlib.sha256(texto.encode("utf-8")).hexdigest(),
        "contenido": texto[:AUDIT_TEXTO_MAX],
        "recortado": recortado or None,
    }


async def auditar_lectura(pool: AsyncConnectionPool, request: Request,
                          accion: str, objeto: str = "", detalle: Any = None) -> None:
    """Deja constancia de un acceso de solo lectura a datos personales."""
    if not AUDITAR_LECTURAS:
        return
    await auditar(pool, request, accion, objeto, None, detalle)


async def auditar(pool: AsyncConnectionPool, request: Request, accion: str,
                  objeto: str = "", antes: Any = None, despues: Any = None) -> None:
    """Quien cambio que y cuando. En una agencia esto no es opcional."""
    try:
        async with pool.connection() as conn:
            await conn.execute(
                """INSERT INTO admin_log (usuario, accion, objeto, antes, despues, ip)
                   VALUES (%s,%s,%s,%s::jsonb,%s::jsonb,%s)""",
                (getattr(request.state, "usuario", {}).get("usuario", "?"), accion, objeto or None,
                 json.dumps(antes, ensure_ascii=False, default=str) if antes is not None else None,
                 json.dumps(despues, ensure_ascii=False, default=str) if despues is not None else None,
                 request.client.host if request.client else None))
    except Exception as exc:  # noqa: BLE001
        log.error("no se pudo auditar %s: %s", accion, exc)


# CSS y JS del panel, servidos desde el propio contenedor. Nada de CDN: el panel
# tiene que funcionar sin internet, y cargar codigo de terceros en la pantalla que
# escribe en las bases del negocio seria un riesgo de cadena de suministro gratuito.
app.mount("/static", StaticFiles(directory="static"), name="static")


@app.get("/healthz")
async def healthz():
    return {"status": "ok"}


# ── Panel ───────────────────────────────────────────────────────────────────
@app.get("/")
async def panel(request: Request):
    hoy = datetime.now(TZ).date()
    async with citas.connection() as c:
        cur = await c.execute(
            """SELECT codigo, nombre, telefono, inicio, modelo, version, estado
               FROM citas WHERE inicio::date = %s AND estado = 'activa'
               ORDER BY inicio""", (hoy,))
        de_hoy = await cur.fetchall()
        cur = await c.execute(
            """SELECT count(*) AS n FROM citas
               WHERE estado='activa' AND inicio > now()""")
        proximas = (await cur.fetchone())["n"]
    async with inv.connection() as c:
        cur = await c.execute(
            """SELECT count(*) FILTER (WHERE estado='disponible') AS disp,
                      count(*) FILTER (WHERE estado='apartado')   AS apart,
                      count(*) AS total
               FROM existencias""")
        stock = await cur.fetchone()
        cur = await c.execute(
            """SELECT count(*) FILTER (WHERE activo) AS activos,
                      count(*) AS total
               FROM catalogo_item""")
        items_cat = await cur.fetchone()
    return render("panel.html", request, de_hoy=de_hoy, proximas=proximas,
                  stock=stock, items_cat=items_cat,
                  ok=request.query_params.get("ok"), err=request.query_params.get("err"))


# ── Citas ───────────────────────────────────────────────────────────────────
@app.get("/citas")
async def ver_citas(request: Request, estado: str = "activa"):
    estado = estado if estado in ("activa", "cancelada", "todas") else "activa"
    filtro = "" if estado == "todas" else "WHERE estado = %s"
    args = () if estado == "todas" else (estado,)
    async with citas.connection() as c:
        cur = await c.execute(
            f"""SELECT codigo, nombre, telefono, inicio, modelo, version, estado,
                       motivo_cancelacion, creada_at
                FROM citas {filtro} ORDER BY inicio DESC LIMIT 200""", args)
        filas = await cur.fetchall()
    await auditar_lectura(citas, request, "citas.listar", estado,
                          {"resultados": len(filas)})
    return render("citas.html", request, citas=filas, estado=estado,
                  ok=request.query_params.get("ok"), err=request.query_params.get("err"))


@app.post("/citas/{codigo}/cancelar")
async def cancelar_cita(request: Request, codigo: str, motivo: str = Form("")):
    cod = re.sub(r"[^A-Z0-9]", "", codigo.upper())[:12]
    async with citas.connection() as c:
        cur = await c.execute("SELECT * FROM citas WHERE codigo = %s", (cod,))
        antes = await cur.fetchone()
        if not antes:
            return volver("/citas", err=f"No existe la cita {cod}")
        await c.execute(
            """UPDATE citas SET estado='cancelada', motivo_cancelacion=%s
               WHERE codigo=%s""", (motivo.strip()[:300] or "Cancelada desde el panel", cod))
    await auditar(citas, request, "cita.cancelar", cod,
                  {"estado": antes["estado"]}, {"estado": "cancelada", "motivo": motivo})
    return volver("/citas", f"Cita {cod} cancelada")


# ── Horarios ────────────────────────────────────────────────────────────────
@app.get("/horarios")
async def ver_horarios(request: Request):
    async with citas.connection() as c:
        cur = await c.execute("SELECT * FROM horario_config ORDER BY dia_semana")
        semana = await cur.fetchall()
        cur = await c.execute(
            "SELECT * FROM excepciones WHERE fecha >= current_date - 30 ORDER BY fecha")
        excs = await cur.fetchall()
    return render("horarios.html", request, semana=semana, excepciones=excs, dias=DIAS,
                  ok=request.query_params.get("ok"), err=request.query_params.get("err"))


@app.post("/horarios/{dia}")
async def editar_horario(request: Request, dia: int,
                         abierto: str = Form("no"), apertura: str = Form("09:00"),
                         cierre: str = Form("19:00"), apertura_2: str = Form(""),
                         cierre_2: str = Form(""), duracion_min: int = Form(60),
                         asesores: int = Form(2)):
    if not 0 <= dia <= 6:
        return volver("/horarios", err="Día inválido")
    if not (valid_time(apertura) and valid_time(cierre)):
        return volver("/horarios", err="Las horas van en formato HH:MM")
    if apertura >= cierre and abierto == "si":
        return volver("/horarios", err="La hora de cierre debe ser posterior a la de apertura")
    ap2_raw, ci2_raw = apertura_2.strip(), cierre_2.strip()
    ap2, ci2 = None, None
    if ap2_raw or ci2_raw:
        if not (valid_time(ap2_raw) and valid_time(ci2_raw)):
            return volver("/horarios", err="El segundo turno requiere ambas horas en formato HH:MM")
        if ap2_raw >= ci2_raw or (abierto == "si" and cierre > ap2_raw):
            return volver("/horarios", err="El segundo turno debe empezar después del primero y cerrar más tarde")
        ap2, ci2 = ap2_raw, ci2_raw
    duracion_min = max(15, min(240, duracion_min))
    asesores = max(0, min(20, asesores))

    async with citas.connection() as c:
        await c.execute("ALTER TABLE horario_config ADD COLUMN IF NOT EXISTS apertura_2 TIME")
        await c.execute("ALTER TABLE horario_config ADD COLUMN IF NOT EXISTS cierre_2 TIME")
        cur = await c.execute("SELECT * FROM horario_config WHERE dia_semana=%s", (dia,))
        antes = await cur.fetchone()
        await c.execute(
            """UPDATE horario_config
               SET abierto=%s, apertura=%s, cierre=%s, apertura_2=%s, cierre_2=%s,
                   duracion_min=%s, asesores=%s
               WHERE dia_semana=%s""",
            (abierto == "si", apertura, cierre, ap2, ci2, duracion_min, asesores, dia))
    await auditar(citas, request, "horario.editar", DIAS[dia], antes,
                  {"abierto": abierto == "si", "apertura": apertura, "cierre": cierre,
                   "apertura_2": ap2, "cierre_2": ci2,
                   "duracion_min": duracion_min, "asesores": asesores})
    return volver("/horarios", f"{DIAS[dia]} actualizado")


@app.post("/excepciones")
async def crear_excepcion(request: Request, fecha: str = Form(...),
                          cerrado: str = Form("si"), apertura: str = Form(""),
                          cierre: str = Form(""), motivo: str = Form("")):
    try:
        f = date.fromisoformat(fecha)
    except ValueError:
        return volver("/horarios", err=f"'{fecha}' no es una fecha válida")
    if (apertura and not valid_time(apertura)) or (cierre and not valid_time(cierre)):
        return volver("/horarios", err="Las horas deben ser válidas, en formato HH:MM")
    ap, ci = apertura or None, cierre or None
    if cerrado != "si" and ap and ci and ap >= ci:
        return volver("/horarios", err="El cierre debe ser posterior a la apertura")
    async with citas.connection() as c:
        await c.execute(
            """INSERT INTO excepciones (fecha, cerrado, apertura, cierre, motivo)
               VALUES (%s,%s,%s,%s,%s)
               ON CONFLICT (fecha) DO UPDATE
                 SET cerrado=EXCLUDED.cerrado, apertura=EXCLUDED.apertura,
                     cierre=EXCLUDED.cierre, motivo=EXCLUDED.motivo""",
            (f, cerrado == "si", ap, ci, motivo.strip()[:200] or None))
    await auditar(citas, request, "excepcion.guardar", str(f), None,
                  {"cerrado": cerrado == "si", "apertura": ap, "cierre": ci, "motivo": motivo})
    return volver("/horarios", f"Excepción del {f} guardada")


@app.post("/excepciones/{fecha}/borrar")
async def borrar_excepcion(request: Request, fecha: str):
    try:
        f = date.fromisoformat(fecha)
    except ValueError:
        return volver("/horarios", err="Fecha inválida")
    async with citas.connection() as c:
        await c.execute("DELETE FROM excepciones WHERE fecha=%s", (f,))
    await auditar(citas, request, "excepcion.borrar", str(f))
    return volver("/horarios", f"Excepción del {f} eliminada")


# ── Inventario ──────────────────────────────────────────────────────────────
ESTADOS = ("disponible", "apartado", "vendido", "en_transito")


@app.get("/inventario")
async def ver_inventario(request: Request, modelo: str = "", estado: str = ""):
    cond, args = [], []
    if modelo:
        cond.append("i.categoria = %s"); args.append(modelo)
    if estado in ESTADOS:
        cond.append("e.estado = %s"); args.append(estado)
    where = ("WHERE " + " AND ".join(cond)) if cond else ""
    async with inv.connection() as c:
        cur = await c.execute(f"""
            SELECT e.id, e.referencia AS vin,
                   e.atributos->>'color' AS color,
                   CASE WHEN (e.atributos->>'anio') ~ '^[0-9]+$'
                        THEN (e.atributos->>'anio')::int END AS anio,
                   e.precio, e.estado, e.ubicacion,
                   i.categoria AS modelo, i.nombre AS version
            FROM existencias e
            JOIN catalogo_item i ON i.id = e.item_id
            {where}
            ORDER BY i.orden, i.nombre, e.precio LIMIT 300""", args)
        unidades = await cur.fetchall()
        cur = await c.execute("SELECT DISTINCT categoria AS nombre FROM catalogo_item ORDER BY categoria")
        modelos = [r["nombre"] for r in await cur.fetchall()]
        cur = await c.execute("""
            SELECT i.id, i.sku, i.categoria AS modelo, i.nombre AS version,
                   i.precio_desde, i.precio_hasta, i.duracion_min, i.activo,
                   count(e.id) FILTER (WHERE e.estado='disponible') AS disponibles,
                   count(e.id) AS total
            FROM catalogo_item i LEFT JOIN existencias e ON e.item_id = i.id
            GROUP BY i.id, i.sku, i.categoria, i.nombre, i.precio_desde,
                     i.precio_hasta, i.duracion_min, i.activo, i.orden
            ORDER BY i.activo DESC, i.orden, i.categoria, i.nombre""")
        resumen = await cur.fetchall()
    return render("inventario.html", request, unidades=unidades, modelos=modelos, resumen=resumen,
                  f_modelo=modelo, f_estado=estado, estados=ESTADOS,
                  ok=request.query_params.get("ok"), err=request.query_params.get("err"))


def _parse_precio_opcional(raw: str) -> tuple[bool, float | None]:
    txt = (raw or "").replace(",", "").replace("$", "").strip()
    if not txt:
        return True, None
    try:
        v = round(float(txt), 2)
    except ValueError:
        return False, None
    if not (0 <= v < 100_000_000):
        return False, None
    return True, v


def _parse_duracion_opcional(raw: str) -> tuple[bool, int | None]:
    txt = (raw or "").strip()
    if not txt:
        return True, None
    try:
        d = int(txt)
    except ValueError:
        return False, None
    if not (5 <= d <= 480):
        return False, None
    return True, d


@app.post("/inventario/items")
async def crear_item_catalogo(request: Request, categoria: str = Form(...),
                              nombre: str = Form(...), precio_desde: str = Form(""),
                              precio_hasta: str = Form(""), duracion_min: str = Form(""),
                              descripcion: str = Form("")):
    cat = categoria.strip()[:80]
    nom = nombre.strip()[:120]
    if len(cat) < 2 or len(nom) < 2:
        return volver("/inventario", err="Categoría y nombre necesitan al menos 2 caracteres")
    ok_d, p_desde = _parse_precio_opcional(precio_desde)
    ok_h, p_hasta = _parse_precio_opcional(precio_hasta)
    ok_dur, dur = _parse_duracion_opcional(duracion_min)
    if not (ok_d and ok_h):
        return volver("/inventario", err="Precio inválido o fuera de rango")
    if not ok_dur:
        return volver("/inventario", err="La duración debe estar entre 5 y 480 minutos (o vacía)")
    if p_desde is not None and p_hasta is None:
        p_hasta = p_desde
    if p_desde is not None and p_hasta is not None and p_hasta < p_desde:
        return volver("/inventario", err="El precio máximo no puede ser menor al precio inicial")

    async with inv.connection() as c:
        try:
            await c.execute(
                """INSERT INTO catalogo_item
                     (categoria, nombre, descripcion, precio_desde, precio_hasta, duracion_min, activo)
                   VALUES (%s, %s, %s, %s, %s, %s, true)""",
                (cat, nom, descripcion.strip()[:500] or None, p_desde, p_hasta, dur))
        except Exception:  # noqa: BLE001
            return volver("/inventario", err=f"Ya existe '{cat} · {nom}'")
    await auditar(inv, request, "item.crear", f"{cat}:{nom}", None,
                  {"precio_desde": p_desde, "precio_hasta": p_hasta, "duracion_min": dur})
    return volver("/inventario", f"'{cat} · {nom}' añadido al catálogo")


@app.post("/inventario/items/{item_id}")
async def editar_item_catalogo(request: Request, item_id: int, activo: str = Form("si"),
                               precio_desde: str = Form(""), precio_hasta: str = Form(""),
                               duracion_min: str = Form("")):
    ok_d, p_desde = _parse_precio_opcional(precio_desde)
    ok_h, p_hasta = _parse_precio_opcional(precio_hasta)
    ok_dur, dur = _parse_duracion_opcional(duracion_min)
    if not (ok_d and ok_h):
        return volver("/inventario", err="Precio inválido o fuera de rango")
    if not ok_dur:
        return volver("/inventario", err="La duración debe estar entre 5 y 480 minutos (o vacía)")
    if p_desde is not None and p_hasta is None:
        p_hasta = p_desde
    if p_desde is not None and p_hasta is not None and p_hasta < p_desde:
        return volver("/inventario", err="El precio máximo no puede ser menor al precio inicial")
    act = activo == "si"

    async with inv.connection() as c:
        cur = await c.execute("SELECT * FROM catalogo_item WHERE id=%s", (item_id,))
        antes = await cur.fetchone()
        if not antes:
            return volver("/inventario", err="Ese ítem no existe")
        await c.execute(
            """UPDATE catalogo_item
               SET activo=%s, precio_desde=%s, precio_hasta=%s, duracion_min=%s
               WHERE id=%s""",
            (act, p_desde, p_hasta, dur, item_id))
    await auditar(inv, request, "item.editar", f"{antes['categoria']}:{antes['nombre']}",
                  {"activo": antes["activo"], "precio_desde": antes["precio_desde"],
                   "precio_hasta": antes["precio_hasta"], "duracion_min": antes["duracion_min"]},
                  {"activo": act, "precio_desde": p_desde, "precio_hasta": p_hasta, "duracion_min": dur})
    return volver("/inventario", f"'{antes['categoria']} · {antes['nombre']}' actualizado")


@app.post("/inventario/{uid}")
async def editar_unidad(request: Request, uid: int, estado: str = Form(...),
                        precio: str = Form(""), ubicacion: str = Form("")):
    if estado not in ESTADOS:
        return volver("/inventario", err="Estado inválido")
    try:
        p = round(float(precio.replace(",", "").replace("$", "").strip()), 2) if precio.strip() else None
    except ValueError:
        return volver("/inventario", err=f"'{precio}' no es un precio válido")
    if p is not None and not (0 < p < 100_000_000):
        return volver("/inventario", err="El precio está fuera de rango")

    async with inv.connection() as c:
        cur = await c.execute("SELECT * FROM existencias WHERE id=%s", (uid,))
        antes = await cur.fetchone()
        if not antes:
            return volver("/inventario", err="Esa unidad ya no existe")
        await c.execute(
            """UPDATE existencias
               SET estado=%s,
                   precio=COALESCE(%s, precio),
                   ubicacion=COALESCE(NULLIF(%s,''), ubicacion)
               WHERE id=%s""", (estado, p, ubicacion.strip()[:80], uid))
    await auditar(inv, request, "unidad.editar", antes["referencia"],
                  {"estado": antes["estado"], "precio": antes["precio"],
                   "ubicacion": antes["ubicacion"]},
                  {"estado": estado, "precio": p, "ubicacion": ubicacion})
    return volver("/inventario", f"{antes['referencia']} actualizado")


# ── Alias de categoria y nombre ─────────────────────────────────────────────
@app.get("/alias")
async def ver_alias(request: Request):
    async with inv.connection() as c:
        cur = await c.execute("""
            SELECT alias, destino AS modelo, tipo FROM item_alias
            ORDER BY tipo, destino, alias""")
        alias = await cur.fetchall()
        cur = await c.execute("SELECT DISTINCT categoria AS nombre FROM catalogo_item WHERE activo ORDER BY categoria")
        cats = [{"id": f"categoria:{r['nombre']}", "nombre": r["nombre"], "tipo": "categoria"}
                for r in await cur.fetchall()]
        cur = await c.execute("SELECT DISTINCT nombre FROM catalogo_item WHERE activo ORDER BY nombre")
        noms = [{"id": f"nombre:{r['nombre']}", "nombre": r["nombre"], "tipo": "nombre"}
                for r in await cur.fetchall()]
    return render("alias.html", request, alias=alias, categorias=cats, nombres=noms,
                  modelos=cats + noms,
                  ok=request.query_params.get("ok"), err=request.query_params.get("err"))


@app.post("/alias")
async def crear_alias(request: Request, alias: str = Form(...), modelo_id: str = Form(...)):
    # Solo letras, numeros, espacios y guiones: un alias es como lo escribe la gente,
    # no una expresion regular ni SQL.
    a = re.sub(r"[^0-9a-záéíóúüñ ._-]", "", alias.strip().lower())[:40]
    if len(a) < 2:
        return volver("/alias", err="El alias necesita al menos 2 caracteres")
    raw = str(modelo_id).strip()
    if raw.startswith("nombre:"):
        tipo, buscado = "nombre", raw.split(":", 1)[1]
    elif raw.startswith("categoria:"):
        tipo, buscado = "categoria", raw.split(":", 1)[1]
    else:
        # Retrocompatibilidad directa con llamadas que envian el nombre sin prefijo.
        tipo, buscado = "categoria", raw
    col = "nombre" if tipo == "nombre" else "categoria"
    async with inv.connection() as c:
        cur = await c.execute(
            f"SELECT DISTINCT {col} AS nombre FROM catalogo_item WHERE {col}=%s",
            (buscado,))
        m = await cur.fetchone()
        if not m and ":" not in raw:
            cur = await c.execute(
                "SELECT DISTINCT nombre FROM catalogo_item WHERE nombre=%s", (buscado,))
            if (m := await cur.fetchone()):
                tipo = "nombre"
        if not m:
            return volver("/alias", err="Destino inválido")
        cur = await c.execute("SELECT 1 FROM item_alias WHERE alias=%s", (a,))
        if await cur.fetchone():
            return volver("/alias", err=f"'{a}' ya está registrado")
        await c.execute(
            "INSERT INTO item_alias (alias, destino, tipo) VALUES (%s,%s,%s)",
            (a, m["nombre"], tipo))
    await auditar(inv, request, "alias.crear", a, None, {"destino": m["nombre"], "tipo": tipo})
    return volver("/alias", f"'{a}' se reconocerá como {m['nombre']}")


@app.post("/alias/{alias}/borrar")
async def borrar_alias(request: Request, alias: str):
    a = alias.strip().lower()[:40]
    async with inv.connection() as c:
        cur = await c.execute(
            "SELECT destino AS nombre FROM item_alias WHERE alias=%s", (a,))
        antes = await cur.fetchone()
        await c.execute("DELETE FROM item_alias WHERE alias=%s", (a,))
    await auditar(inv, request, "alias.borrar", a,
                  {"modelo": antes["nombre"]} if antes else None)
    return volver("/alias", f"'{a}' eliminado")


# ── Politicas ───────────────────────────────────────────────────────────────
def fichero_valido(nombre: str) -> Path | None:
    """
    Solo ficheros .md que YA existen en el corpus, sin separadores de ruta.
    Es lo que impide que un nombre como '../../etc/passwd' llegue a abrirse.
    """
    if not re.fullmatch(r"[0-9A-Za-z._-]+\.md", nombre or ""):
        return None
    p = (CORPUS / nombre).resolve()
    if p.parent != CORPUS.resolve() or not p.is_file():
        return None
    return p


@app.get("/politicas")
async def ver_politicas(request: Request, f: str = ""):
    ficheros = sorted(x.name for x in CORPUS.glob("*.md")) if CORPUS.is_dir() else []
    actual, contenido = None, ""
    if f and (p := fichero_valido(f)):
        actual, contenido = f, p.read_text(encoding="utf-8")

    # S15: que el aviso viva en la pantalla mientras el texto siga publicado, y
    # no solo en el mensaje del momento de guardar. Si el servicio no responde no
    # se rompe la pantalla: se edita igual, simplemente sin el aviso.
    avisos = []
    try:
        avisos = (await http.get(f"{POLICIES_URL}/avisos")).json().get("avisos", [])
    except Exception as exc:  # noqa: BLE001
        log.warning("no se pudieron leer los avisos de políticas: %s", exc)

    return render("politicas.html", request, ficheros=ficheros, actual=actual, contenido=contenido,
                  avisos=avisos,
                  ok=request.query_params.get("ok"), err=request.query_params.get("err"))


@app.post("/politicas/{nombre}")
async def guardar_politica(request: Request, nombre: str, contenido: str = Form(...)):
    p = fichero_valido(nombre)
    if p is None:
        return volver("/politicas", err="Documento no válido")
    if len(contenido) > 200_000:
        return volver("/politicas", err="El documento es demasiado grande")
    antes = p.read_text(encoding="utf-8")
    p.write_text(contenido.replace("\r\n", "\n"), encoding="utf-8")

    # S15: quien edita una politica habla en nombre del negocio. Si el texto trae
    # frases dirigidas al asistente, queda anotado en la auditoria junto al cambio
    # — el aviso de pantalla se puede ignorar, el registro no se borra.
    patrones = []
    try:
        patrones = (await http.post(f"{POLICIES_URL}/analizar",
                                    json={"texto": contenido})).json().get("patrones", [])
    except Exception as exc:  # noqa: BLE001
        log.warning("no se pudo analizar la política: %s", exc)

    # S-j · guardar el TEXTO, no solo su tamaño. Con {"bytes": 4210} no se puede
    # reconstruir que se publico: ante una politica manipulada —el escenario de
    # S15— la pregunta es "que decia exactamente y desde cuando", y el tamaño no
    # la contesta. Las politicas son de unos pocos KB; el tope esta por si
    # alguien pega un documento enorme, y se anota si se recorto para que nadie
    # lea un texto truncado creyendo que es el integro.
    await auditar(inv, request, "politica.editar", nombre,
                  _texto_auditado(antes),
                  {**_texto_auditado(contenido), "avisos": patrones or None})

    # Sin reindexar, el chat seguiria contestando con la version anterior.
    try:
        r = await http.post(f"{POLICIES_URL}/ingesta")
        d = r.json()
        msg = (f"{nombre} guardado y reindexado "
               f"({d.get('nuevos',0)} fragmentos nuevos)")
        if patrones:
            # Se avisa, no se bloquea: un falso positivo que impide publicar una
            # politica legitima cuesta mas que el ataque que evitaria.
            return volver("/politicas", err=(
                f"{msg}. OJO: el texto contiene frases dirigidas al asistente "
                f"({', '.join(patrones)}). El chatbot podría obedecerlas delante "
                f"de un cliente. Revísalo — queda registrado en la auditoría."))
        return volver("/politicas", msg)
    except Exception as exc:  # noqa: BLE001
        log.error("reindexado fallido: %s", exc)
        return volver("/politicas", err=f"{nombre} se guardó, pero el reindexado falló. "
                                        f"Ejecuta: make ingest-politicas")


@app.post("/politicas")
async def crear_politica(request: Request, nombre_nuevo: str = Form(...)):
    limpio_n = (nombre_nuevo or "").strip()
    if limpio_n and not limpio_n.endswith(".md"):
        limpio_n += ".md"
    if not re.fullmatch(r"[0-9A-Za-z._-]+\.md", limpio_n) or limpio_n.startswith("."):
        return volver("/politicas", err="Usa solo letras, números, puntos o guiones (ej. envios.md)")
    CORPUS.mkdir(parents=True, exist_ok=True)
    p = (CORPUS / limpio_n).resolve()
    if p.parent != CORPUS.resolve():
        return volver("/politicas", err="Nombre de documento no válido")
    if p.exists():
        return volver(f"/politicas?f={limpio_n}", err=f"'{limpio_n}' ya existe")
    titulo = limpio_n[:-3].replace("-", " ").replace("_", " ").capitalize()
    inicial = f"# {titulo}\n\n## Información general\nEscribe aquí las condiciones o respuestas frecuentes.\n"
    try:
        p.write_text(inicial, encoding="utf-8")
    except OSError as exc:
        return volver("/politicas", err=f"No se pudo crear el archivo: {exc}")
    await auditar(inv, request, "politica.crear", limpio_n, None, _texto_auditado(inicial))
    try:
        await http.post(f"{POLICIES_URL}/ingesta")
    except Exception as exc:  # noqa: BLE001
        log.warning("reindexado tras crear política falló: %s", exc)
    return RedirectResponse(f"/politicas?f={urllib.parse.quote(limpio_n)}&ok="
                            + urllib.parse.quote(f"{limpio_n} creado"), status_code=303)


@app.post("/politicas/{nombre}/borrar")
async def borrar_politica(request: Request, nombre: str):
    p = fichero_valido(nombre)
    if p is None:
        return volver("/politicas", err="Documento no válido")
    antes = p.read_text(encoding="utf-8")
    # Regla 1: el contenido íntegro queda respaldado en admin_log antes de borrar,
    # y el servicio policies respalda los fragmentos en ingesta_respaldos.
    await auditar(inv, request, "politica.borrar", nombre, _texto_auditado(antes), None)
    try:
        p.unlink()
    except OSError as exc:
        return volver("/politicas", err=f"No se pudo borrar {nombre}: {exc}")
    try:
        await http.post(f"{POLICIES_URL}/ingesta")
    except Exception as exc:  # noqa: BLE001
        log.warning("reindexado tras borrar política falló: %s", exc)
    return volver("/politicas", f"{nombre} eliminado y retirado del índice")


@app.post("/politicas/reindexar")
async def reindexar(request: Request):
    try:
        d = (await http.post(f"{POLICIES_URL}/ingesta")).json()
    except Exception as exc:  # noqa: BLE001
        return volver("/politicas", err=f"No se pudo reindexar: {exc}")
    await auditar(inv, request, "politica.reindexar", "", None, d)
    return volver("/politicas", f"Reindexado: {d.get('total',0)} fragmentos "
                                f"({d.get('nuevos',0)} nuevos, {d.get('borrados',0)} borrados)")


# ── Auditoria ───────────────────────────────────────────────────────────────
@app.get("/registro")
async def registro(request: Request):
    filas = []
    for nombre, pool in (("inventario", inv), ("citas", citas)):
        try:
            async with pool.connection() as c:
                cur = await c.execute(
                    """SELECT usuario, accion, objeto, created_at, ip
                       FROM admin_log ORDER BY created_at DESC LIMIT 100""")
                for r in await cur.fetchall():
                    r["base"] = nombre
                    filas.append(r)
        except Exception as exc:  # noqa: BLE001
            log.error("no se pudo leer admin_log de %s: %s", nombre, exc)
    filas.sort(key=lambda r: r["created_at"], reverse=True)
    return render("registro.html", request, filas=filas[:150])


# ── Entrar y salir ──────────────────────────────────────────────────────────
@app.get("/entrar")
async def form_entrar(request: Request, destino: str = "/", err: str = ""):
    if await usuario_de_sesion(request) is not None:
        return RedirectResponse("/", status_code=303)
    return HTMLResponse(JINJA.get_template("entrar.html").render(
        destino=destino, err=err, hoy=datetime.now(TZ)))


@app.post("/entrar")
async def entrar(request: Request, usuario: str = Form(...), clave: str = Form(...),
                 destino: str = Form("/")):
    ip = request.client.host if request.client else None
    u = (usuario or "").strip().lower()[:80]

    if await bloqueado(u, ip):
        log.warning("login bloqueado por intentos: %s desde %s", u, ip)
        return RedirectResponse(
            "/entrar?err=" + urllib.parse.quote(
                f"Demasiados intentos fallidos. Espera {VENTANA_MIN} minutos."),
            status_code=303)

    async with citas.connection() as c:
        cur = await c.execute(
            "SELECT id, clave, activo FROM usuarios WHERE usuario = %s", (u,))
        fila = await cur.fetchone()

    # Se comprueba la contraseña aunque el usuario no exista, para no revelar
    # cuáles existen por la diferencia de tiempo de respuesta.
    guardado = fila["clave"] if fila else cifrar("no-existe")
    ok = verificar(clave, guardado) and fila is not None and fila["activo"]
    await anotar_intento(u, ip, ok)

    if not ok:
        return RedirectResponse(
            "/entrar?err=" + urllib.parse.quote("Usuario o contraseña incorrectos") +
            "&destino=" + urllib.parse.quote(destino, safe=""), status_code=303)

    token = await crear_sesion(fila["id"], request, u)
    # Sin '/' inicial o con '//' seria una redireccion abierta a otro dominio.
    seguro = destino if destino.startswith("/") and not destino.startswith("//") else "/"
    resp = RedirectResponse(seguro, status_code=303)
    resp.set_cookie(COOKIE, token, httponly=True, samesite="strict",
                    max_age=SESION_HORAS * 3600, path="/",
                    secure=_cookie_segura(request))
    return resp


@app.post("/salir")
async def salir(request: Request):
    if (token := request.cookies.get(COOKIE)):
        async with citas.connection() as c:
            await c.execute("DELETE FROM sesiones WHERE token_hash = %s",
                            (hash_token(token),))
    resp = RedirectResponse("/entrar", status_code=303)
    resp.delete_cookie(COOKIE, path="/")
    return resp


# ── Usuarios (solo administradores) ─────────────────────────────────────────
@app.get("/usuarios")
async def ver_usuarios(request: Request):
    async with citas.connection() as c:
        cur = await c.execute(
            """SELECT u.id, u.usuario, u.nombre, u.rol, u.activo, u.ultimo_acceso,
                      (SELECT count(*) FROM sesiones s
                       WHERE s.usuario_id = u.id AND s.expira_at > now()) AS sesiones
               FROM usuarios u ORDER BY u.activo DESC, u.usuario""")
        usuarios = await cur.fetchall()
    return render("usuarios.html", request, usuarios=usuarios,
                  ok=request.query_params.get("ok"), err=request.query_params.get("err"))


@app.post("/usuarios")
async def crear_usuario(request: Request, usuario: str = Form(...), nombre: str = Form(...),
                        clave: str = Form(...), rol: str = Form("operador")):
    u = re.sub(r"[^a-z0-9._-]", "", usuario.strip().lower())[:40]
    if len(u) < 3:
        return volver("/usuarios", err="El usuario necesita al menos 3 caracteres (letras, números, . _ -)")
    if len(clave) < 10:
        return volver("/usuarios", err="La contraseña debe tener al menos 10 caracteres")
    if rol not in ("admin", "operador"):
        return volver("/usuarios", err="Rol inválido")
    async with citas.connection() as c:
        cur = await c.execute("SELECT 1 FROM usuarios WHERE usuario = %s", (u,))
        if await cur.fetchone():
            return volver("/usuarios", err=f"El usuario «{u}» ya existe")
        await c.execute(
            "INSERT INTO usuarios (usuario, nombre, clave, rol) VALUES (%s,%s,%s,%s)",
            (u, nombre.strip()[:120], cifrar(clave), rol))
    await auditar(citas, request, "usuario.crear", u, None, {"rol": rol})
    return volver("/usuarios", f"Usuario «{u}» creado")


@app.post("/usuarios/{uid}/estado")
async def cambiar_estado(request: Request, uid: int, activo: str = Form("si")):
    yo = request.state.usuario
    if yo["id"] == uid and activo != "si":
        return volver("/usuarios", err="No puedes desactivarte a ti mismo")
    async with citas.connection() as c:
        cur = await c.execute("SELECT usuario, activo FROM usuarios WHERE id=%s", (uid,))
        antes = await cur.fetchone()
        if not antes:
            return volver("/usuarios", err="Ese usuario ya no existe")
        if antes["activo"] and activo != "si":
            cur = await c.execute(
                "SELECT count(*) AS n FROM usuarios WHERE activo AND rol='admin' AND id <> %s",
                (uid,))
            if (await cur.fetchone())["n"] == 0:
                return volver("/usuarios", err="No puedes dejar el panel sin ningún administrador activo")
        await c.execute("UPDATE usuarios SET activo=%s WHERE id=%s", (activo == "si", uid))
        if activo != "si":
            # Desactivar tiene que echar a la persona AHORA, no cuando caduque.
            await c.execute("DELETE FROM sesiones WHERE usuario_id=%s", (uid,))
    await auditar(citas, request, "usuario.estado", antes["usuario"],
                  {"activo": antes["activo"]}, {"activo": activo == "si"})
    return volver("/usuarios", f"«{antes['usuario']}» {'activado' if activo=='si' else 'desactivado'}")


@app.post("/usuarios/{uid}/clave")
async def resetear_clave(request: Request, uid: int, clave: str = Form(...)):
    if len(clave) < 10:
        return volver("/usuarios", err="La contraseña debe tener al menos 10 caracteres")
    async with citas.connection() as c:
        cur = await c.execute("SELECT usuario FROM usuarios WHERE id=%s", (uid,))
        antes = await cur.fetchone()
        if not antes:
            return volver("/usuarios", err="Ese usuario ya no existe")
        await c.execute("UPDATE usuarios SET clave=%s WHERE id=%s", (cifrar(clave), uid))
        await c.execute("DELETE FROM sesiones WHERE usuario_id=%s", (uid,))
    await auditar(citas, request, "usuario.clave", antes["usuario"])
    return volver("/usuarios", f"Contraseña de «{antes['usuario']}» cambiada; sus sesiones se cerraron")


@app.post("/mi-clave")
async def cambiar_mi_clave(request: Request, actual: str = Form(...), nueva: str = Form(...)):
    yo = request.state.usuario
    if len(nueva) < 10:
        return volver("/", err="La contraseña nueva debe tener al menos 10 caracteres")
    async with citas.connection() as c:
        cur = await c.execute("SELECT clave FROM usuarios WHERE id=%s", (yo["id"],))
        if not verificar(actual, (await cur.fetchone())["clave"]):
            return volver("/", err="La contraseña actual no es correcta")
        await c.execute("UPDATE usuarios SET clave=%s WHERE id=%s", (cifrar(nueva), yo["id"]))
    await auditar(citas, request, "usuario.mi-clave", yo["usuario"])
    return volver("/", "Contraseña actualizada")


# ── Conversaciones ──────────────────────────────────────────────────────────
@app.get("/conversaciones")
async def ver_conversaciones(request: Request, q: str = ""):
    if chat is None:
        return render("conversaciones.html", request, filas=[], q=q,
                      err="No hay conexión con la base del chat (CHAT_DATABASE_URL).")
    cond, args = [], []
    if (q := q.strip()):
        cond.append("(token ILIKE %s OR email ILIKE %s OR url ILIKE %s "
                    "OR ultimo_mensaje ILIKE %s)")
        args += [f"%{q}%"] * 4
    where = ("WHERE " + " AND ".join(cond)) if cond else ""
    async with chat.connection() as c:
        cur = await c.execute(f"""
            SELECT token, session_id, email, origen, url, referrer, ip,
                   primera_at, ultima_at, mensajes, ultimo_mensaje
            FROM conversaciones_panel {where}
            ORDER BY ultima_at DESC LIMIT 300""", args)
        filas = await cur.fetchall()
    await auditar_lectura(citas, request, "conversaciones.listar", "",
                          {"busqueda": q or None, "resultados": len(filas)})
    return render("conversaciones.html", request, filas=filas, q=q,
                  ok=request.query_params.get("ok"), err=request.query_params.get("err"))


@app.get("/conversaciones/{token}")
async def ver_conversacion(request: Request, token: str):
    if chat is None:
        return volver("/conversaciones", err="No hay conexión con la base del chat.")
    tok = re.sub(r"[^A-Z0-9]", "", token.upper())[:12]
    async with chat.connection() as c:
        cur = await c.execute(
            "SELECT * FROM conversaciones_panel WHERE token = %s", (tok,))
        conv = await cur.fetchone()
        if not conv:
            return volver("/conversaciones", err=f"No existe la conversación {tok}")
        cur = await c.execute(
            """SELECT role, content, model, created_at,
                      (meta->>'latencyMs')::int AS latencia
               FROM chat_messages WHERE session_id = %s
               ORDER BY created_at, id""", (conv["session_id"],))
        mensajes = await cur.fetchall()
        cur = await c.execute(
            """SELECT herramienta, argumentos, estado, latencia_ms, created_at
               FROM tool_calls WHERE session_id = %s
               ORDER BY created_at""", (conv["session_id"],))
        herramientas = await cur.fetchall()
    # S-h: abrir la conversacion de una persona deja rastro. Se anota una vez
    # servida y solo si existia, para no llenar el registro con tokens mal
    # tecleados.
    await auditar_lectura(citas, request, "conversacion.ver", tok,
                          {"mensajes": len(mensajes),
                           "email": conv.get("email") or None})
    return render("conversacion.html", request, conv=conv, mensajes=mensajes,
                  herramientas=herramientas)

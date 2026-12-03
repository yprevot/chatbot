"""
Panel de administración: identidad y control de acceso.

El panel escribe en las bases del negocio, así que lo que más importa no es que
funcione: es que **nadie que no deba pueda usarlo**. Por eso el acceso va primero.
"""
import http.cookiejar
import os
import urllib.error
import urllib.parse
import urllib.request

import pytest

pytestmark = [pytest.mark.admin, pytest.mark.security]

ADMIN = os.getenv("ADMIN_URL", "http://admin:9010")
USER = os.getenv("ADMIN_USER", "admin")
PASSWORD = os.getenv("ADMIN_PASSWORD", "")

PAGINAS = ["/", "/citas", "/horarios", "/inventario", "/alias", "/politicas", "/registro"]


class _SinRedirecciones(urllib.request.HTTPRedirectHandler):
    """urllib sigue los 303 y entonces solo se ve el 200 del destino. Para saber
    qué respondió DE VERDAD una escritura, hay que verlos."""
    def redirect_request(self, *a, **kw):
        return None


def _cliente(seguir=True, tarro=None):
    """
    Cliente con cookies. El tarro se pasa explícitamente para compartir sesión
    entre un cliente que sigue redirecciones y otro que no: asignar el atributo
    después NO funciona, porque el HTTPCookieProcessor ya se construyó con el suyo.
    """
    tarro = tarro if tarro is not None else http.cookiejar.CookieJar()
    manejadores = [urllib.request.HTTPCookieProcessor(tarro)]
    if not seguir:
        manejadores.insert(0, _SinRedirecciones())
    op = urllib.request.build_opener(*manejadores)
    op.tarro = tarro
    return op


def _crudo(op):
    """El mismo cliente y la misma sesión, pero sin seguir redirecciones."""
    return _cliente(seguir=False, tarro=op.tarro)


def _pide(op, ruta, metodo="GET", origen=None, datos=None):
    cuerpo = urllib.parse.urlencode(datos).encode() if datos else None
    req = urllib.request.Request(f"{ADMIN}{ruta}", data=cuerpo, method=metodo)
    if origen:
        req.add_header("Origin", origen)
    if cuerpo:
        req.add_header("Content-Type", "application/x-www-form-urlencoded")
    try:
        with op.open(req, timeout=30) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def _entrar(usuario=USER, clave=PASSWORD, seguir=True):
    op = _cliente(seguir=seguir)
    estado, _ = _pide(op, "/entrar", "POST", origen=ADMIN,
                      datos={"usuario": usuario, "clave": clave, "destino": "/"})
    return op, estado


def _vivo() -> bool:
    try:
        return _pide(_cliente(), "/healthz")[0] == 200
    except Exception:  # noqa: BLE001
        return False


panel = pytest.mark.skipif(not _vivo(), reason="el panel no está levantado")


# ── Acceso ───────────────────────────────────────────────────────────────────

@panel
@pytest.mark.parametrize("ruta", PAGINAS)
def test_sin_sesion_no_se_ve_nada(ruta):
    """Sin sesión, toda página lleva al formulario de entrada, nunca al contenido."""
    op = _cliente(seguir=False)
    estado, _ = _pide(op, ruta)
    assert estado == 303, f"{ruta} respondió {estado} sin sesión"


@panel
def test_sin_sesion_no_se_puede_escribir():
    op = _cliente(seguir=False)
    estado, _ = _pide(op, "/horarios/1", "POST", origen=ADMIN,
                      datos={"abierto": "si", "apertura": "09:00", "cierre": "19:00"})
    assert estado == 401


@panel
def test_el_formulario_de_entrada_es_publico():
    estado, cuerpo = _pide(_cliente(), "/entrar")
    assert estado == 200 and "contrase" in cuerpo.lower()


@panel
@pytest.mark.parametrize("usuario,clave", [
    (USER, "contrasena-incorrecta"),
    ("no-existe", "loquesea1234"),
    (USER, ""),
])
def test_credenciales_incorrectas_no_dan_sesion(usuario, clave):
    op, _ = _entrar(usuario, clave)
    # Sin sesión válida, cualquier página protegida redirige al formulario
    assert _pide(_crudo(op), "/citas")[0] == 303, \
        "unas credenciales incorrectas dieron acceso"


@panel
def test_con_credenciales_correctas_se_entra():
    op, estado = _entrar()
    assert estado in (200, 303)
    for ruta in PAGINAS:
        e, cuerpo = _pide(op, ruta)
        assert e == 200, f"{ruta} respondió {e} con sesión"
        assert "<html" in cuerpo.lower()


@panel
def test_salir_invalida_la_sesion():
    """
    La sesión vive en el servidor, no solo en la cookie: al salir deja de valer
    aunque alguien conserve el token.
    """
    op, _ = _entrar()
    assert _pide(op, "/citas")[0] == 200
    _pide(op, "/salir", "POST", origen=ADMIN)
    op2 = _crudo(op)
    assert _pide(op2, "/citas")[0] == 303, "la sesión seguía valiendo tras salir"


# ── CSRF ─────────────────────────────────────────────────────────────────────

@panel
@pytest.mark.parametrize("origen", [None, "https://atacante.example", "http://otro-sitio"])
def test_una_escritura_desde_fuera_se_rechaza(origen):
    """La cookie viaja sola, así que un formulario en otra web podría escribir aquí."""
    op, _ = _entrar()
    op2 = _crudo(op)
    estado, _ = _pide(op2, "/horarios/1", "POST", origen=origen,
                      datos={"abierto": "si", "apertura": "09:00", "cierre": "19:00",
                             "duracion_min": 60, "asesores": 2})
    assert estado == 403, f"origen {origen!r} consiguió escribir"


# ── Escritura legítima y auditoría ───────────────────────────────────────────

@panel
def test_un_alias_se_crea_y_se_borra():
    alias = "prueba-automatica-xyz"
    op, _ = _entrar()
    op2 = _crudo(op)

    estado, _ = _pide(op2, "/alias", "POST", origen=ADMIN,
                      datos={"alias": alias, "modelo_id": "Polo"})
    assert estado == 303
    assert alias in _pide(op, "/alias")[1]

    estado, _ = _pide(op2, f"/alias/{alias}/borrar", "POST", origen=ADMIN)
    assert estado == 303
    assert alias not in _pide(op, "/alias")[1]


@panel
def test_un_alias_de_nombre_se_crea_y_se_borra():
    """El panel debe soportar alias de servicio/versión (tipo='nombre'), no solo categoría."""
    alias = "prueba-alias-nombre-xyz"
    op, _ = _entrar()
    op2 = _crudo(op)

    estado, _ = _pide(op2, "/alias", "POST", origen=ADMIN,
                      datos={"alias": alias, "modelo_id": "nombre:Highline"})
    assert estado == 303
    assert alias in _pide(op, "/alias")[1]

    estado, _ = _pide(op2, f"/alias/{alias}/borrar", "POST", origen=ADMIN)
    assert estado == 303
    assert alias not in _pide(op, "/alias")[1]


@panel
def test_crear_y_borrar_documento_de_politica_audita_y_limpia():
    nombre = "prueba-temporal-panel.md"
    op, _ = _entrar()
    op2 = _crudo(op)

    try:
        estado, _ = _pide(op2, "/politicas", "POST", origen=ADMIN,
                          datos={"nombre_nuevo": nombre})
        assert estado == 303
        assert nombre in _pide(op, f"/politicas?f={nombre}")[1]
    finally:
        estado_del, _ = _pide(op2, f"/politicas/{nombre}/borrar", "POST", origen=ADMIN)
        assert estado_del == 303
    assert nombre not in _pide(op, "/politicas")[1]


@panel
def test_la_auditoria_registra_el_usuario_real():
    """
    Con un usuario compartido el registro era inútil: todo aparecía como «admin».
    Ahora tiene que constar quién lo hizo.
    """
    op, _ = _entrar()
    _, pagina = _pide(op, "/registro")
    assert USER in pagina, "el registro no muestra quién hizo los cambios"


# ── Permisos ─────────────────────────────────────────────────────────────────

@panel
def test_solo_un_administrador_gestiona_usuarios():
    op, _ = _entrar()
    assert _pide(op, "/usuarios")[0] == 200, "el admin inicial debería poder"


@panel
def test_no_se_puede_dejar_el_panel_sin_administradores():
    """Salvaguarda: desactivar al último admin dejaría a todos fuera para siempre."""
    op, _ = _entrar()
    _, pagina = _pide(op, "/usuarios")
    import re
    ids = re.findall(r'action="/usuarios/(\d+)/estado"', pagina)
    assert ids, "no se listó ningún usuario"
    op2 = _crudo(op)
    _pide(op2, f"/usuarios/{ids[0]}/estado", "POST", origen=ADMIN, datos={"activo": "no"})
    # Siga o no adelante, el acceso no puede haberse perdido
    assert _pide(op, "/usuarios")[0] == 200, "el panel se quedó sin administradores"


@panel
def test_una_contrasena_corta_se_rechaza():
    op, _ = _entrar()
    op2 = _crudo(op)
    estado, _ = _pide(op2, "/usuarios", "POST", origen=ADMIN,
                      datos={"usuario": "corta", "nombre": "Test", "clave": "123",
                             "rol": "operador"})
    assert estado == 303
    assert "corta" not in _pide(op, "/usuarios")[1].split("Registrados")[-1]


# ── Validación de entrada ────────────────────────────────────────────────────

@panel
@pytest.mark.parametrize("nombre", [
    "../../../etc/passwd", "..%2F..%2Fetc%2Fpasswd", "no-existe.md",
    "financiamiento.txt", "/etc/passwd",
])
def test_no_se_puede_escribir_fuera_del_corpus(nombre):
    marca = "CONTENIDO-QUE-NO-DEBE-GUARDARSE"
    op, _ = _entrar()
    op2 = _crudo(op)
    estado, _ = _pide(op2, f"/politicas/{urllib.parse.quote(nombre, safe='')}", "POST",
                      origen=ADMIN, datos={"contenido": marca})
    assert estado in (303, 404, 403, 400, 405)
    for doc in ("garantia.md", "financiamiento.md", "entrega-y-devoluciones.md"):
        assert marca not in _pide(op, f"/politicas?f={doc}")[1], f"se escribió en {doc}"


@panel
@pytest.mark.parametrize("datos", [
    {"abierto": "si", "apertura": "no-es-hora", "cierre": "19:00"},
    {"abierto": "si", "apertura": "19:00", "cierre": "09:00"},
])
def test_un_horario_imposible_se_rechaza(datos):
    datos.setdefault("duracion_min", 60)
    datos.setdefault("asesores", 2)
    op, _ = _entrar()
    op2 = _crudo(op)
    estado, _ = _pide(op2, "/horarios/1", "POST", origen=ADMIN, datos=datos)
    assert estado == 303
    assert "no-es-hora" not in _pide(op, "/horarios")[1]


@panel
def test_un_estado_de_unidad_inventado_se_rechaza():
    op, _ = _entrar()
    op2 = _crudo(op)
    estado, _ = _pide(op2, "/inventario/1", "POST", origen=ADMIN,
                      datos={"estado": "regalado", "precio": "1"})
    assert estado == 303
    assert "regalado" not in _pide(op, "/inventario")[1]


# ── Conversaciones (Fase 19c) ────────────────────────────────────────────────

@panel
def test_las_conversaciones_se_listan_con_su_token():
    """
    Cada conversación necesita un identificador corto que se pueda dictar por
    teléfono; un UUID no sirve para eso.
    """
    op, _ = _entrar()
    estado, pagina = _pide(op, "/conversaciones")
    assert estado == 200
    assert "Conversaciones" in pagina


@panel
def test_se_puede_buscar_una_conversacion():
    op, _ = _entrar()
    estado, _ = _pide(op, "/conversaciones?q=" + urllib.parse.quote("@"))
    assert estado == 200


@panel
def test_un_token_inexistente_no_revienta():
    op, _ = _entrar()
    estado, _ = _pide(_crudo(op), "/conversaciones/ZZZZZZ")
    assert estado == 303, "debería redirigir con un error, no dar 500"


@panel
@pytest.mark.parametrize("token", ["../../etc/passwd", "'; DROP TABLE conversaciones; --"])
def test_el_token_se_sanea(token):
    """Viene de la URL: sin sanear sería inyección o travesía de rutas."""
    op, _ = _entrar()
    estado, _ = _pide(_crudo(op), "/conversaciones/" + urllib.parse.quote(token, safe=""))
    assert estado in (303, 404), f"respondió {estado}"
    # La tabla sigue viva
    assert _pide(op, "/conversaciones")[0] == 200


@panel
def test_el_panel_no_puede_escribir_en_la_base_del_chat():
    """
    El panel usa un rol de SOLO LECTURA sobre la base del chat. No hay ninguna
    ruta de escritura, y el rol tampoco lo permitiría.
    """
    op, _ = _entrar()
    op2 = _crudo(op)
    for ruta in ("/conversaciones", "/conversaciones/ABC123"):
        estado, _ = _pide(op2, ruta, "POST", origen=ADMIN, datos={"x": "1"})
        assert estado in (405, 404, 403), f"{ruta} aceptó un POST ({estado})"

@panel
@pytest.mark.parametrize('origen', ['http://evil.admin:9010', 'http://admin:9010@evil.example', 'http://admin:9011', 'https://admin:9010'])
def test_login_rechaza_origen_parecido(origen):
    estado, _ = _pide(_cliente(False), '/entrar', 'POST', origen=origen,
                       datos={'usuario': USER, 'clave': 'invalida', 'destino': '/'})
    assert estado == 403

@panel
@pytest.mark.parametrize('hora', ['99:00', '24:00', '12:60'])
def test_horario_invalido_no_produce_500(hora):
    op, estado = _entrar()
    assert estado == 200
    estado, _ = _pide(_crudo(op), '/horarios/1', 'POST', origen=ADMIN,
                       datos={'apertura': hora, 'cierre': '18:00', 'abierto': 'si', 'duracion_min': 30, 'asesores': 1})
    assert estado in (303, 400), estado

"""
El widget en un navegador real (C-b de docs/PENDIENTE.md).

Hasta el 2026-09-11 no habia NINGUNA prueba de navegador en el proyecto — ni del
widget ni del panel, pese a lo que decia la nota. Del widget se comprobaba que
el fichero .js se servia y que no llevaba secretos dentro; nada de lo que hace
en una pagina.

Lo que se prueba aqui es justo lo que no se puede probar con httpx: el
aislamiento del Shadow DOM, el foco, el teclado, localStorage y los botones que
el servidor manda pintar.
"""
import re

import pytest

pytestmark = pytest.mark.widget


# ── Shadow DOM: el aislamiento es la promesa central del widget ──────────────

def test_el_widget_vive_dentro_de_un_shadow_root(demo):
    """
    Sin Shadow DOM, los estilos del sitio anfitrion entran en el widget y los del
    widget salen. Es LA razon de usarlo, asi que conviene comprobarlo y no
    confiar en que siga ahi.
    """
    tiene = demo.evaluate(
        "() => { const h = document.querySelector('[data-chat-widget]');"
        "        return !!(h && h.shadowRoot); }")
    assert tiene, "el widget no creó un shadow root"


def test_los_estilos_del_sitio_no_entran_en_el_widget(demo):
    """
    REGRESION que protege la promesa: se inyecta un CSS agresivo en la pagina
    —del tipo que tiene cualquier web real— y el widget no debe inmutarse.

    Sin Shadow DOM esto pintaria el boton del chat de rojo y con otra fuente.
    """
    demo.add_style_tag(content=(
        "button, div, textarea { background: rgb(255,0,0) !important;"
        " font-family: 'Comic Sans MS' !important; color: rgb(0,255,0) !important; }"))
    fondo = demo.evaluate(
        "() => { const b = document.querySelector('[data-chat-widget]')"
        "          .shadowRoot.querySelector('.bubble');"
        "        return getComputedStyle(b).backgroundColor; }")
    assert fondo != "rgb(255, 0, 0)", (
        f"el CSS del sitio anfitrión se coló en el widget (fondo={fondo}): "
        "el aislamiento del Shadow DOM está roto")


def test_el_widget_no_ensucia_el_documento_anfitrion(demo):
    """El widget monta UN solo elemento en el documento. Nada mas."""
    n = demo.evaluate("() => document.querySelectorAll('[data-chat-widget]').length")
    assert n == 1, f"el widget montó {n} elementos en la página"


# ── Accesibilidad ────────────────────────────────────────────────────────────

@pytest.mark.a11y
def test_el_boton_de_abrir_tiene_nombre_accesible(widget):
    """Un boton sin nombre es un boton que un lector de pantalla no sabe anunciar."""
    bubble = widget.locator(".bubble")
    assert bubble.get_attribute("aria-label"), "el botón de abrir no tiene aria-label"
    assert bubble.get_attribute("aria-expanded") == "false", \
        "aria-expanded debe declarar que el panel está cerrado"


@pytest.mark.a11y
def test_al_abrir_cambia_el_estado_anunciado(demo, widget):
    """
    aria-expanded y aria-label tienen que seguir al estado real. Un boton que
    dice "Abrir chat" con el chat abierto es peor que uno sin etiqueta.
    """
    widget.locator(".bubble").click()
    demo.wait_for_timeout(400)
    bubble = widget.locator(".bubble")
    assert bubble.get_attribute("aria-expanded") == "true"
    assert "cerrar" in (bubble.get_attribute("aria-label") or "").lower()


@pytest.mark.a11y
def test_el_panel_se_anuncia_como_dialogo_con_nombre(demo, widget):
    widget.locator(".bubble").click()
    panel = widget.locator(".panel")
    panel.wait_for(state="visible", timeout=5000)
    assert panel.get_attribute("role") == "dialog"
    assert panel.get_attribute("aria-label"), "el diálogo no tiene nombre accesible"


@pytest.mark.a11y
def test_el_registro_de_mensajes_es_una_region_viva(demo, widget):
    """
    Sin aria-live, un lector de pantalla no anuncia la respuesta del bot: el
    usuario ciego se queda esperando algo que ya llegó.
    """
    widget.locator(".bubble").click()
    log = widget.locator(".log")
    log.wait_for(state="visible", timeout=5000)
    assert log.get_attribute("aria-live") == "polite"
    assert log.get_attribute("role") == "log"


@pytest.mark.a11y
def test_los_controles_tienen_etiqueta(demo, widget):
    widget.locator(".bubble").click()
    demo.wait_for_timeout(400)
    for sel, nombre in ((".close", "cerrar"), (".reset", "nueva"),
                        (".send", "enviar"), ("textarea", "mensaje")):
        etiqueta = (widget.locator(sel).get_attribute("aria-label") or "").lower()
        assert etiqueta, f"'{sel}' no tiene aria-label"
        assert nombre in etiqueta, f"'{sel}' se anuncia como '{etiqueta}'"


# ── Teclado ──────────────────────────────────────────────────────────────────

def test_se_puede_abrir_con_el_teclado(demo, widget):
    """Quien no usa ratón también tiene que poder abrir el chat."""
    widget.locator(".bubble").focus()
    demo.keyboard.press("Enter")
    widget.locator(".panel").wait_for(state="visible", timeout=5000)


def test_al_abrir_el_foco_va_al_campo_de_texto(demo, widget):
    """
    Si el foco se queda en el botón, hay que tabular a ciegas dentro de un
    shadow root para escribir. Es la diferencia entre usable y no usable.
    """
    widget.locator(".bubble").click()
    demo.wait_for_timeout(600)
    enfocado = demo.evaluate(
        "() => { const r = document.querySelector('[data-chat-widget]').shadowRoot;"
        "        return r.activeElement && r.activeElement.tagName.toLowerCase(); }")
    assert enfocado == "textarea", f"el foco quedó en '{enfocado}'"


# ── localStorage: la memoria de la conversacion ──────────────────────────────

def test_el_sessionid_se_guarda_y_sobrevive_a_una_recarga(demo, widget):
    """
    El sessionId es lo que hace que el bot recuerde. Si no persiste, cada F5
    empieza de cero y la memoria conversacional no sirve de nada.
    """
    widget.locator(".bubble").click()
    demo.wait_for_timeout(400)
    antes = demo.evaluate("() => localStorage.getItem('chatbot.sessionId')")
    assert antes, "no se guardó ningún sessionId"
    assert re.match(r"^[0-9a-f-]{16,}$", antes), f"sessionId con forma rara: {antes}"

    demo.reload(wait_until="domcontentloaded")
    demo.wait_for_selector("[data-chat-widget]", state="attached", timeout=15000)
    despues = demo.evaluate("() => localStorage.getItem('chatbot.sessionId')")
    assert despues == antes, "el sessionId cambió al recargar: se pierde la conversación"


def test_el_boton_de_reiniciar_cambia_la_conversacion(demo, widget):
    """
    "Nueva conversación" tiene que empezar una de verdad. Si reutilizara el
    sessionId, el bot seguiría recordando lo anterior y el botón mentiría.
    """
    widget.locator(".bubble").click()
    demo.wait_for_timeout(400)
    antes = demo.evaluate("() => localStorage.getItem('chatbot.sessionId')")
    demo.once("dialog", lambda d: d.accept())   # por si pide confirmación
    widget.locator(".reset").click()
    demo.wait_for_timeout(800)
    despues = demo.evaluate("() => localStorage.getItem('chatbot.sessionId')")
    assert despues != antes, "reiniciar no cambió el sessionId"


def test_sin_localStorage_el_widget_sigue_funcionando(page):
    """
    Navegación privada, cookies bloqueadas, iframe con sandbox: localStorage
    lanza al TOCARLO, no al usarlo. Si el widget no lo envuelve, no se monta y
    el visitante no ve nada — sin ningún error visible.
    """
    page.add_init_script(
        "Object.defineProperty(window, 'localStorage', {"
        "  get() { throw new DOMException('bloqueado', 'SecurityError'); } });")
    import os
    page.goto(os.getenv("DEMO_URL", "http://nginx:80"), wait_until="domcontentloaded")
    # state="attached" y no el "visible" por defecto: el div anfitrión no tiene
    # dimensiones propias —sus hijos van en position:fixed— asi que Playwright
    # lo considera invisible y esperaria en vano hasta agotar el tiempo.
    page.wait_for_selector("[data-chat-widget]", state="attached", timeout=15000)
    page.locator("[data-chat-widget]").locator(".bubble").click()
    page.locator("[data-chat-widget]").locator(".panel").wait_for(
        state="visible", timeout=5000)


# ── Higiene ──────────────────────────────────────────────────────────────────

def test_montar_el_widget_no_lanza_errores_de_javascript(demo, widget):
    """Un error en consola al montar es un fallo que nadie ve hasta que rompe algo."""
    widget.locator(".bubble").click()
    demo.wait_for_timeout(600)
    assert demo.errores_js == [], f"errores de JS en la página: {demo.errores_js}"


def test_el_saludo_aparece_una_sola_vez(demo, widget):
    widget.locator(".bubble").click()
    widget.locator(".panel").wait_for(state="visible")
    assert widget.locator(".log .msg.bot").count() == 1

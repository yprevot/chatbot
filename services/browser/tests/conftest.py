"""
Configuracion del banco de pruebas de navegador (C-b).

Corre DENTRO de chatnet, asi que llega a la demo por el nombre del servicio
(`nginx`) igual que el resto del stack. El widget se prueba embebido en la
pagina de demostracion, que es exactamente como lo usa una web real: cargado con
una sola etiqueta <script> desde otro documento.

Por que un navegador de verdad y no httpx: todo lo que hace especial a este
widget —Shadow DOM, foco, localStorage, botones que aparecen al vuelo— solo
existe cuando hay un DOM. Una peticion HTTP al .js comprueba que el fichero se
sirve, no que funcione.
"""
import os

import pytest

DEMO = os.getenv("DEMO_URL", "http://nginx:80")


@pytest.fixture(scope="session")
def browser_context_args(browser_context_args):
    # Sin esto, un fallo de red silencioso parece un fallo del widget.
    return {**browser_context_args, "ignore_https_errors": True,
            "viewport": {"width": 1280, "height": 900}}


@pytest.fixture
def demo(page):
    """La pagina de demostracion, con el widget ya montado."""
    errores = []
    page.on("pageerror", lambda e: errores.append(str(e)))
    page.goto(DEMO, wait_until="domcontentloaded")
    # El widget se carga con `defer` y se monta despues: se espera al host, no a
    # un numero magico de milisegundos.
    # state="attached" y no el "visible" por defecto: el div anfitrión no tiene
    # dimensiones propias —sus hijos van en position:fixed— asi que Playwright
    # lo considera invisible y esperaria en vano hasta agotar el tiempo.
    page.wait_for_selector("[data-chat-widget]", state="attached", timeout=15000)
    page.errores_js = errores
    return page


@pytest.fixture
def widget(demo):
    """El shadow root del widget. Playwright lo atraviesa solo con los selectores CSS."""
    return demo.locator("[data-chat-widget]")

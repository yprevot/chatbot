"""
Configuracion compartida del banco de pruebas.

El contenedor corre DENTRO de la red del stack, asi que llega a los servicios por
su nombre (nginx, litellm, postgres) y no por localhost. Eso permite probar cosas
que desde el host no se ven, como que el orquestador no esta publicado.
"""
import os
import time
import uuid

import httpx
import psycopg
import pytest

EDGE = os.getenv("EDGE_URL", "http://nginx:80")
LITELLM = os.getenv("LITELLM_URL", "http://litellm:4000")
# S-b: clave virtual propia del banco de pruebas. Si no la hay todavia se
# repliega a la master key, igual que los servicios.
LITELLM_KEY = os.getenv("LITELLM_KEY") or os.environ["LITELLM_MASTER_KEY"]
DB_URL = os.environ["DATABASE_URL"]
ALLOWED_ORIGIN = os.getenv("ALLOWED_ORIGIN", "http://localhost:8011")
# Timeout generoso: con Ollama en CPU el primer turno carga el modelo en memoria.
MODEL_TIMEOUT = float(os.getenv("MODEL_TIMEOUT", "150"))


class _BackoffClient(httpx.Client):
    """
    Cliente que reintenta ante un 429.

    El edge limita a 20 peticiones/minuto por IP y toda la bateria sale de la misma
    IP, asi que sin esto los tests se estorban entre ellos. La alternativa —relajar
    el rate-limit para que pasen las pruebas— seria falsear justo lo que se quiere
    proteger. Un cliente real tambien haria backoff.
    """
    RETRIES = 8
    WAIT = 3.2   # rate=20r/m => una cada 3 s

    def request(self, *args, **kwargs):
        r = super().request(*args, **kwargs)
        for _ in range(self.RETRIES):
            if r.status_code != 429:
                return r
            time.sleep(self.WAIT)
            r = super().request(*args, **kwargs)
        return r


@pytest.fixture(scope="session")
def edge():
    with _BackoffClient(base_url=EDGE, timeout=MODEL_TIMEOUT) as c:
        yield c


@pytest.fixture(scope="session")
def edge_raw():
    """Sin reintentos: para poder comprobar que el rate-limit existe de verdad."""
    with httpx.Client(base_url=EDGE, timeout=30) as c:
        yield c


@pytest.fixture(scope="session")
def gateway():
    with httpx.Client(base_url=LITELLM, timeout=MODEL_TIMEOUT,
                      headers={"Authorization": f"Bearer {LITELLM_KEY}"}) as c:
        yield c


@pytest.fixture
def db():
    with psycopg.connect(DB_URL) as conn:
        yield conn


@pytest.fixture
def session_id():
    """Una sesion nueva por test: sin esto los tests se contaminan entre si."""
    return f"test-{uuid.uuid4()}"


@pytest.fixture
def say(edge):
    """Manda un mensaje al chat como lo haria el widget (con Origin permitido)."""
    def _say(session_id, message, origin=ALLOWED_ORIGIN, **kw):
        headers = {"Content-Type": "application/json"}
        if origin:
            headers["Origin"] = origin
        return edge.post("/api/chat", headers=headers,
                         json={"sessionId": session_id, "message": message}, **kw)
    return _say


def wait_for(fn, timeout=30, interval=0.5):
    """Espera a que algo asincrono ocurra sin dormir a ciegas."""
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            last = fn()
            if last:
                return last
        except Exception as exc:  # noqa: BLE001
            last = exc
        time.sleep(interval)
    raise AssertionError(f"no se cumplio la condicion en {timeout}s (ultimo: {last!r})")

"""Que el stack esta en pie y el edge hace su trabajo."""
import pytest

pytestmark = pytest.mark.smoke


def test_healthz_responde_ok(edge):
    r = edge.get("/healthz")
    assert r.status_code == 200
    assert "ok" in r.text


def test_la_demo_sirve_html(edge):
    r = edge.get("/")
    assert r.status_code == 200
    assert "<html" in r.text.lower()


def test_el_widget_se_sirve_como_javascript(edge):
    r = edge.get("/widget/chat-widget.js")
    assert r.status_code == 200
    assert "javascript" in r.headers.get("content-type", "")
    # Si esto crece de golpe, alguien metio una dependencia en un widget que
    # presume de no tenerlas.
    assert len(r.content) < 80_000, "el widget ha engordado de forma sospechosa"


def test_el_widget_es_cacheable(edge):
    r = edge.get("/widget/chat-widget.js")
    assert "max-age" in r.headers.get("cache-control", "")


def test_metodo_no_permitido(edge):
    assert edge.get("/api/chat").status_code == 405


def test_cuerpo_demasiado_grande_se_rechaza_en_el_edge(edge):
    # 16 KB es el limite; el edge debe cortarlo ANTES de llegar al orquestador.
    r = edge.post("/api/chat",
                  headers={"Content-Type": "application/json",
                           "Origin": "http://localhost:8011"},
                  content=b'{"sessionId":"x","message":"' + b"A" * 40_000 + b'"}')
    assert r.status_code == 413


def test_ruta_inexistente(edge):
    assert edge.get("/no-existe-esta-ruta").status_code in (404, 502)

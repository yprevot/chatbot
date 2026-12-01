#!/usr/bin/env python3
"""Pruebas de scripts/gen-llm-config.py. Sin red, sin Docker, sin tocar el .env real.

    python3 scripts/tests/test_gen_llm_config.py        (o:  make test-scripts)
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest

RAIZ = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
GEN = os.path.join(RAIZ, "scripts", "gen-llm-config.py")
CATALOGO = os.path.join(RAIZ, "services", "litellm", "providers.json")

# Valores inconfundibles: si alguno aparece en el YAML generado, hay una fuga.
SECRETOS = {"OPENAI_API_KEY": "sk-proj-SECRETO-openai-0123456789",
            "OPENROUTER_API_KEY": "sk-or-v1-SECRETO-openrouter-9876543210"}

BASE = {
    "LLM_PROFILE": "cloud",
    "CLOUD_DATA_POLICY": "cualquiera",
    "CLOUD_CHAT_MODEL": "openrouter/nex-agi/nex-n2.5-pro:free",
    "CLOUD_FAST_MODEL": "openrouter/nex-agi/nex-n2.5-mini:free",
    "CLOUD_SMART_MODEL": "openrouter/nvidia/nemotron-3-super-120b-a12b:free",
    **SECRETOS,
}


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.env = os.path.join(self.dir.name, ".env")
        self.out = os.path.join(self.dir.name, "config.generated.yaml")

    def generar(self, valores, *extra):
        with open(self.env, "w", encoding="utf-8") as f:
            for k, v in valores.items():
                f.write(f"{k}={v}\n")
        return subprocess.run(
            [sys.executable, GEN, "--env", self.env, "--catalogo", CATALOGO, "--salida", self.out, *extra],
            capture_output=True, text=True)

    def yaml(self):
        with open(self.out, encoding="utf-8") as f:
            return f.read()

    def fallbacks(self):
        """{alias: [destinos]} leido del bloque 'fallbacks:' del YAML generado."""
        res, dentro = {}, False
        for linea in self.yaml().splitlines():
            if linea.strip() == "fallbacks:":
                dentro = True
                continue
            if dentro:
                if not linea.startswith("    - "):
                    break
                alias, lista = linea.strip()[2:].split(": ", 1)
                res[alias] = json.loads(lista)
        return res

    def alias_modelo(self, alias):
        """Id del modelo detras del alias (primer despliegue con ese model_name)."""
        lineas = self.yaml().splitlines()
        i = lineas.index(f"  - model_name: {alias}")
        return lineas[i + 2].split("model: ", 1)[1].strip().strip('"')


class Cadenas(Base):
    def test_perfil_local_deja_todo_en_local(self):
        r = self.generar({**BASE, "LLM_PROFILE": "local"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("openai", self.yaml().split("fallbacks:")[1])
        self.assertEqual(self.alias_modelo("chat-default"), "os.environ/OLLAMA_CHAT_MODEL_ID")
        self.assertEqual(self.fallbacks()["chat-fast"], ["local-small", "local-qwen"])

    def test_cadena_por_defecto_openai_openrouter_local(self):
        r = self.generar(BASE)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.alias_modelo("chat-default"), "openai/gpt-4.1-mini")
        self.assertEqual(self.fallbacks()["chat-default"], ["openrouter-default", "local-qwen"])
        self.assertEqual(self.fallbacks()["chat-fast"], ["openrouter-fast", "local-small", "local-qwen"])

    def test_el_local_es_siempre_el_ultimo_aunque_no_se_pida(self):
        r = self.generar({**BASE, "LLM_CHAIN_DEFAULT": "openrouter,openai"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.alias_modelo("chat-default"), "openrouter/nex-agi/nex-n2.5-pro:free")
        self.assertEqual(self.fallbacks()["chat-default"], ["openai-default", "local-qwen"])

    def test_el_orden_lo_manda_el_env(self):
        r = self.generar({**BASE, "LLM_CHAIN_SMART": "openrouter,openai,local"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.fallbacks()["chat-smart"], ["openai-smart", "local-qwen"])

    def test_un_proveedor_sin_clave_se_omite_con_aviso_y_no_rompe(self):
        sin = {k: v for k, v in BASE.items() if k != "OPENAI_API_KEY"}
        r = self.generar(sin)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("openai: sin OPENAI_API_KEY", r.stderr)
        self.assertEqual(self.alias_modelo("chat-default"), "openrouter/nex-agi/nex-n2.5-pro:free")
        self.assertNotIn("openai-default", self.yaml())

    def test_una_clave_en_blanco_cuenta_como_ausente(self):
        r = self.generar({**BASE, "OPENAI_API_KEY": "   "})
        self.assertIn("openai: sin OPENAI_API_KEY", r.stderr)

    def test_modelo_sobreescrito_en_el_env(self):
        r = self.generar({**BASE, "OPENAI_CHAT_MODEL": "gpt-4o-mini"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.alias_modelo("chat-default"), "openai/gpt-4o-mini")

    def test_proveedor_desconocido_es_un_error_claro(self):
        r = self.generar({**BASE, "LLM_CHAIN_DEFAULT": "openai,mistral"})
        self.assertEqual(r.returncode, 2)
        self.assertIn("mistral", r.stderr)

    def test_perfil_invalido_es_un_error(self):
        self.assertEqual(self.generar({**BASE, "LLM_PROFILE": "hibrido"}).returncode, 2)


class PoliticaDeDatos(Base):
    def test_no_entrena_excluye_el_tier_gratuito_y_dice_por_que(self):
        r = self.generar({**BASE, "CLOUD_DATA_POLICY": "no-entrena"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("openrouter excluido de chat-default", r.stderr)
        self.assertNotIn("openrouter-default", self.yaml())
        self.assertEqual(self.alias_modelo("chat-default"), "openai/gpt-4.1-mini")
        self.assertEqual(self.fallbacks()["chat-default"], ["local-qwen"])

    def test_no_entrena_es_el_valor_por_defecto(self):
        sin_politica = {k: v for k, v in BASE.items() if k != "CLOUD_DATA_POLICY"}
        r = self.generar(sin_politica)
        self.assertIn("excluido", r.stderr)
        self.assertNotIn("openrouter-default", self.yaml())

    def test_cualquiera_avisa_de_los_que_entrenan(self):
        r = self.generar(BASE)
        self.assertIn("AVISO openrouter en chat-default: datos=entrena", r.stderr)

    def test_un_modelo_de_pago_de_openrouter_no_se_da_por_seguro(self):
        r = self.generar({**BASE, "CLOUD_DATA_POLICY": "no-entrena",
                          "CLOUD_CHAT_MODEL": "openrouter/anthropic/claude-sonnet-4.5"})
        self.assertIn("datos=desconocido", r.stderr)

    def test_politica_invalida_es_un_error(self):
        self.assertEqual(self.generar({**BASE, "CLOUD_DATA_POLICY": "quizas"}).returncode, 2)


class Seguridad(Base):
    def test_ningun_secreto_en_el_yaml_generado(self):
        self.generar(BASE)
        texto = self.yaml()
        for var, valor in SECRETOS.items():
            self.assertNotIn(valor, texto, f"el valor de {var} esta en el fichero generado")
            self.assertIn(f"os.environ/{var}", texto)

    def test_ningun_secreto_en_stdout_ni_stderr(self):
        r = self.generar(BASE, "--listar")
        for valor in SECRETOS.values():
            self.assertNotIn(valor, r.stdout + r.stderr)

    def test_el_catalogo_versionado_no_contiene_secretos(self):
        with open(CATALOGO, encoding="utf-8") as f:
            texto = f.read()
        for marca in ("sk-", "AIza", "Bearer "):
            self.assertNotIn(marca, texto)


class Determinismo(Base):
    def test_misma_entrada_mismo_fichero(self):
        self.generar(BASE)
        a = self.yaml()
        self.generar(BASE)
        self.assertEqual(a, self.yaml())

    def test_comprobar_detecta_un_fichero_desactualizado(self):
        self.generar(BASE)
        self.assertEqual(self.generar(BASE, "--comprobar").returncode, 0)
        self.assertEqual(self.generar({**BASE, "LLM_CHAIN_DEFAULT": "openrouter"}, "--comprobar").returncode, 1)

    def test_comprobar_sin_fichero_falla(self):
        self.assertEqual(self.generar(BASE, "--comprobar").returncode, 1)

    def test_modelos_lista_los_eslabones_de_nube(self):
        r = self.generar(BASE, "--modelos")
        self.assertEqual(r.stdout.split(), [
            "openai-default", "openai-fast", "openai-smart",
            "openrouter-default", "openrouter-fast", "openrouter-smart"])

    def test_el_yaml_es_valido_si_hay_pyyaml(self):
        if importlib.util.find_spec("yaml") is None:
            self.skipTest("PyYAML no instalado (la validacion real la hace litellm al arrancar)")
        import yaml
        self.generar(BASE)
        datos = yaml.safe_load(self.yaml())
        nombres = [m["model_name"] for m in datos["model_list"]]
        for esperado in ("chat-default", "chat-fast", "chat-smart", "local-qwen", "embed-default", "openai-default"):
            self.assertIn(esperado, nombres)
        for m in datos["model_list"]:
            clave = m["litellm_params"].get("api_key", "")
            self.assertTrue(not clave or clave.startswith("os.environ/"), m["model_name"])


if __name__ == "__main__":
    unittest.main(verbosity=2)

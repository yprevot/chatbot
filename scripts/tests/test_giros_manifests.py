#!/usr/bin/env python3
"""Valida todos los paquetes declarativos docs/giros/*/manifest.json (sin red ni Docker)."""
import json
import pathlib
import unittest

RAIZ = pathlib.Path(__file__).resolve().parents[2]
GIROS = RAIZ / "docs" / "giros"


class ManifiestosGiros(unittest.TestCase):
    def test_existen_los_cuatro_modelos_de_negocio_base(self):
        encontrados = {p.parent.name for p in GIROS.glob("*/manifest.json")}
        self.assertTrue({"agencia", "clinica", "restaurante", "saas"}.issubset(encontrados), encontrados)

    def test_cada_manifiesto_es_completo_y_apunta_a_ficheros_reales(self):
        modos_cta = {"cita", "url", "lead", "ninguno"}
        dominios_validos = {"catalogo", "citas", "politicas", "leads"}
        for mf in sorted(GIROS.glob("*/manifest.json")):
            with self.subTest(giro=mf.parent.name):
                d = json.loads(mf.read_text(encoding="utf-8"))
                self.assertEqual(d["nombre"], mf.parent.name)
                for req in ("descripcion", "business_name", "currency_code",
                            "vocabulario", "tools_enabled", "system_prompt",
                            "seed_catalogo", "corpus_dir"):
                    self.assertIn(req, d)
                for vk in ("item", "items", "categoria", "nombre"):
                    self.assertTrue(d["vocabulario"].get(vk), f"falta vocabulario.{vk}")
                tools = {t.strip() for t in d["tools_enabled"].split(",") if t.strip()}
                self.assertTrue(tools.issubset(dominios_validos), tools)
                cta = d.get("cta") or {}
                modo = cta.get("modo", "cita")
                self.assertIn(modo, modos_cta)
                if modo == "url":
                    self.assertTrue(str(cta.get("url", "")).startswith(("http://", "https://")))
                if "citas" not in tools:
                    self.assertNotEqual(modo, "cita", "un giro sin citas no debe pedir CTA=cita")
                self.assertTrue((RAIZ / d["seed_catalogo"]).is_file(), d["seed_catalogo"])
                if d.get("seed_horarios"):
                    self.assertTrue((RAIZ / d["seed_horarios"]).is_file(), d["seed_horarios"])
                corpus = RAIZ / d["corpus_dir"]
                self.assertTrue(corpus.is_dir(), d["corpus_dir"])
                self.assertTrue(list(corpus.glob("*.md")), f"{corpus} no tiene políticas .md")


if __name__ == "__main__":
    unittest.main(verbosity=2)

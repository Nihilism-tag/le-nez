from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from le_nez import Lab
from le_nez.common import dump


class Sources(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.lab = Lab(self.home)
        self.args = {
            "material_name": "龙涎酮 Iso E Super",
            "cas_number": "54464-57-2",
            "platforms": ["1688"],
            "sourcing_stage": "commercial_bulk",
        }

    def test_supplier_gates(self):
        req = {
            "name": self.args["material_name"],
            "cas_number": self.args["cas_number"],
            "platform": "1688",
            "sourcing_stage": "commercial_bulk",
            "docs": ["COA", "SDS", "IFRA"],
            "moq_grams": 100,
            "pack_grams": 100,
            "dilution_percent": 100,
            "source": "test only",
            "valid_until": "2099-01-01",
            "reviewed": True,
            "unit_price_cny_per_kg": 30,
        }
        quotes = [
            req,
            dict(req, unit_price_cny_per_kg=29),
            dict(req, docs=[]),
            dict(req, reviewed=False),
            dict(req, valid_until="2000-01-01"),
            dict(req, name="wrong name"),
        ]
        (self.home / "quotes.json").write_text(dump(quotes))
        (self.home / "floors.json").write_text(
            dump(
                [
                    {
                        "name": req["name"],
                        "cas_number": req["cas_number"],
                        "dilution_percent": 100,
                        "cny_per_kg": 100,
                        "source": "test only",
                        "valid_until": "2099-01-01",
                    }
                ]
            )
        )
        result = self.lab.call("search_raw_material_suppliers", self.args)
        self.assertEqual(result["offers"], [req])
        self.assertIn("suspected_adulteration", result["warnings"])
        self.assertTrue(
            any(r.get("warning") == "suspected_adulteration" for r in result["rejected"])
        )
        msds_quote = dict(req, docs=["COA", "MSDS", "IFRA"], unit_price_cny_per_kg=50)
        (self.home / "quotes.json").write_text(dump([msds_quote]))
        msds_result = self.lab.call("search_raw_material_suppliers", self.args)
        self.assertEqual(msds_result["offers"], [msds_quote])
        with self.assertRaises(ValueError):
            self.lab.call("search_raw_material_suppliers", dict(self.args, cas_number="54464-57-3"))

    def test_search_requires_evidence_and_respects_focus(self):
        import os
        from unittest.mock import patch

        with patch.dict(os.environ, {"TAVILY_API_KEY": ""}):

            def query(perfume):
                return self.lab.call(
                    "search_perfume_intel",
                    {"perfume_name": perfume, "search_focus": ["inci_ingredients"]},
                )

            self.assertFalse(query("unknown")["evidence"])
            r = query("Le Labo Santal 33")
            self.assertEqual(len(r["evidence"]), 1)
            self.assertIn("lelabofragrances.com", r["evidence"][0]["url"])
            self.assertEqual(r["evidence"][0]["focus"], "inci_ingredients")

    def test_substitution_is_not_a_safety_clearance(self):
        args = {"target_ingredient": "Akigalawood"}
        self.assertTrue(self.lab.call("lookup_ingredient_substitutes", args)["hypotheses"])
        self.assertFalse(
            self.lab.call("lookup_ingredient_substitutes", dict(**args, constraint="ifra_safe"))[
                "hypotheses"
            ]
        )

from decimal import Decimal as D
from unittest import TestCase


class LabTest(TestCase):
    def test_stock_balance(self):
        from le_nez import Lab

        lab = Lab()
        recipe = {
            "total_batch_grams": 50,
            "concentration_percent": 20,
            "ingredients": [
                {"name": "A", "parts_per_thousand": 800, "dilution_percent": 100},
                {"name": "B", "parts_per_thousand": 200, "dilution_percent": 10},
            ],
        }
        r = lab.call("calculate_formula_scaling", recipe)
        self.assertEqual([row["stock_g"] for row in r["lines"]], [8, 2])
        self.assertEqual(r["active_g"], D("8.2"))
        self.assertEqual(r["carrier_g"], D("1.8"))
        self.assertEqual(r["solvent_g"], 40)
        for bad in [0, -5, 100, 199.999, True, float("inf")]:
            recipe["ingredients"][1]["parts_per_thousand"] = bad
            with self.assertRaises(ValueError):
                lab.call("calculate_formula_scaling", recipe)

    def test_screen_combines_isomers_and_reports_unknown(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from le_nez import Lab
        from le_nez.common import dump

        with TemporaryDirectory() as folder:
            lab = Lab(folder)
            args = {
                "ifra_category": "Cat_4_Fine_Fragrance",
                "concentration_percent": 20,
                "restricted_materials": [
                    {"cas_or_name": c, "percent_in_oil": 5}
                    for c in ["54464-57-2", "54464-59-4", "unidentified"]
                ],
            }
            self.assertEqual(lab.call("check_ifra_compliance", args)["status"], "unknown")
            rules = [
                {
                    "id": "test",
                    "cas": ["54464-57-2", "54464-59-4"],
                    "type": "RESTRICTION",
                    "limits": {"4": 1.9},
                }
            ]
            (Path(folder) / "ifra.json").write_text(dump({"source": "test only", "rules": rules}))
            result = lab.call("check_ifra_compliance", args)
            self.assertEqual(result["status"], "blocked")
            self.assertEqual(result["checks"][0]["finished_percent"], 2)
            self.assertEqual(result["unknown"], ["unidentified"])
            self.assertFalse(result["approved"])

    def test_import_worksheet(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from openpyxl import Workbook

        from le_nez.safety import import_overview

        with TemporaryDirectory() as folder:
            path = Path(folder) / "example.xlsx"
            book = Workbook()
            book.active.append(
                [
                    "Key",
                    "CAS numbers",
                    "IFRA Standard type",
                    "Category 4 (%)",
                    "Category 10A (%)",
                    "Category 12 (%)",
                ]
            )
            book.active.append(["IFRA_STD_000", "91-64-5", "RESTRICTION", "0,10", "See Notebox", 0])
            book.save(path)
            report = import_overview(path, Path(folder), "test")
            self.assertEqual(report["rules"][0]["limits"], {"4": D("0.10"), "12": 0})

    def test_pack_rounding_and_cash_are_not_consumption(self):
        from pathlib import Path

        from le_nez import Lab
        from le_nez.common import load

        recipe = load(Path(__file__).parents[1] / "examples/scenario.json")
        result = Lab().call("generate_commercial_bom", recipe)
        self.assertEqual(result["gross_g"], 10000)
        self.assertEqual(result["liquid_per_bottle_cny"], D("1.4"))
        self.assertEqual(result["cogs_cny"], D("3.4"))
        self.assertEqual(result["purchase_cny"], 691)
        self.assertEqual(result["idle_cny"], 11)
        self.assertEqual(result["basis"], "scenario_only")
        del recipe["density_g_ml"]
        with self.assertRaises(ValueError):
            Lab().call("generate_commercial_bom", recipe)

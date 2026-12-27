import json
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from openpyxl import Workbook


class CLITest(TestCase):
    def _run(self, argv: list[str], stdin_text: str = "") -> tuple[int, str]:
        from le_nez.__main__ import main

        buf = StringIO()
        with redirect_stdout(buf):
            code = main(argv, stdin=StringIO(stdin_text))
        return code, buf.getvalue()

    def test_info_tools_kb_and_export_config(self) -> None:
        with TemporaryDirectory() as folder:
            code, out = self._run(["info", "--home", folder])
            self.assertEqual(code, 0)
            info = json.loads(out)
            self.assertEqual(info["agent_name"], "Le Nez")
            self.assertFalse(info["ifra_loaded"])

            code, out = self._run(["tools", "--json"])
            self.assertEqual(code, 0)
            tools = json.loads(out)
            self.assertEqual(len(tools), 6)

            code, out = self._run(["kb", "list"])
            self.assertEqual(code, 0)
            self.assertIn("materials", out)
            self.assertIn("supply_chain", out)

            code, out = self._run(["kb", "search", "54464-57-2"])
            self.assertEqual(code, 0)
            hits = json.loads(out)
            self.assertTrue(hits)
            self.assertIn("Iso E Super", hits[0]["title"])

            export_path = Path(folder) / "bundle.json"
            code, _ = self._run(["export-config", "--output", str(export_path)])
            self.assertEqual(code, 0)
            bundle = json.loads(export_path.read_text(encoding="utf-8"))
            self.assertEqual(len(bundle["tools"]), 6)
            self.assertIn("Le Nez", bundle["system_prompt"])

    def test_call_bom_and_import_ifra_and_offline_chat_commands(self) -> None:
        scenario = Path(__file__).parents[1] / "examples/scenario.json"
        with TemporaryDirectory() as folder:
            code, out = self._run(
                ["call", "generate_commercial_bom", "--file", str(scenario), "--home", folder]
            )
            self.assertEqual(code, 0)
            bom = json.loads(out)
            self.assertEqual(bom["gross_g"], 10000)
            self.assertEqual(bom["cogs_cny"], 3.4)

            xlsx = Path(folder) / "ifra.xlsx"
            wb = Workbook()
            wb.active.append(
                [
                    "Key",
                    "CAS numbers",
                    "IFRA Standard type",
                    "Category 4 (%)",
                    "Category 10A (%)",
                    "Category 12 (%)",
                ]
            )
            wb.active.append(["IFRA_STD_023", "91-64-5", "RESTRICTION", "1.5", "0.52", "33"])
            wb.save(xlsx)

            code, out = self._run(
                ["import-ifra", str(xlsx), "--source", "test-51", "--home", folder]
            )
            self.assertEqual(code, 0)
            imported = json.loads(out)
            self.assertEqual(imported["rules_count"], 1)

            code, out = self._run(
                ["chat", "--home", folder],
                stdin_text="/starters\n/kb 54464-57-2\n/tools\n/quit\n",
            )
            self.assertEqual(code, 0)
            self.assertIn("Le Nez", out)
            self.assertIn("Iso E Super", out)
            self.assertIn("search_perfume_intel", out)

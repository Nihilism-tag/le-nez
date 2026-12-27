import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest import TestCase

PORTABLE_SCHEMA_KEYS = frozenset(
    {
        "type",
        "properties",
        "required",
        "additionalProperties",
        "items",
        "enum",
        "const",
        "oneOf",
        "description",
        "title",
        "default",
        "examples",
    }
)


def _assert_portable_schema(node: dict[str, Any], path: str = "root") -> None:
    for key in node:
        if key not in PORTABLE_SCHEMA_KEYS:
            raise AssertionError(f"Unsupported schema key {path}.{key}")
    if "properties" in node:
        for prop_name, prop_schema in node["properties"].items():
            _assert_portable_schema(prop_schema, f"{path}.properties.{prop_name}")
    if "items" in node and isinstance(node["items"], dict):
        _assert_portable_schema(node["items"], f"{path}.items")
    if "oneOf" in node:
        for idx, branch in enumerate(node["oneOf"]):
            _assert_portable_schema(branch, f"{path}.oneOf[{idx}]")


class MCPServerTest(TestCase):
    def test_mcp_protocol_tools_resources_prompts_and_portable_schemas(self) -> None:
        from le_nez.mcp_server import MCPServer

        with TemporaryDirectory() as folder:
            server = MCPServer(home=Path(folder))

            init = server.handle(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2026-07-28",
                        "capabilities": {},
                        "clientInfo": {"name": "test-client", "version": "1.0"},
                    },
                }
            )
            assert init is not None
            self.assertEqual(init["result"]["protocolVersion"], "2026-07-28")
            self.assertLess(len(init["result"]["instructions"].encode("utf-8")), 32768)

            # Notifications produce no response
            self.assertIsNone(
                server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"})
            )

            tools_resp = server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
            assert tools_resp is not None
            tools = tools_resp["result"]["tools"]
            names = {t["name"] for t in tools}
            self.assertEqual(
                names,
                {
                    "search_perfume_intel",
                    "lookup_ingredient_substitutes",
                    "calculate_formula_scaling",
                    "check_ifra_compliance",
                    "search_raw_material_suppliers",
                    "generate_commercial_bom",
                    "search_perfumery_kb",
                },
            )
            for tool in tools:
                self.assertLessEqual(len(f"mcp__le_nez__{tool['name']}"), 64)
                _assert_portable_schema(tool["inputSchema"], tool["name"])

            # Valid tool call: formula scaling
            call_ok = server.handle(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "calculate_formula_scaling",
                        "arguments": {
                            "total_batch_grams": 50,
                            "concentration_percent": 20,
                            "ingredients": [
                                {
                                    "name": "Iso E Super",
                                    "parts_per_thousand": 1000,
                                    "dilution_percent": 100,
                                }
                            ],
                        },
                    },
                }
            )
            assert call_ok is not None
            self.assertFalse(call_ok["result"]["isError"])
            payload = json.loads(call_ok["result"]["content"][0]["text"])
            self.assertEqual(payload["concentrate_g"], 10)
            self.assertEqual(payload["solvent_g"], 40)

            # Validation error returns isError=True cleanly
            call_bad = server.handle(
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {
                        "name": "calculate_formula_scaling",
                        "arguments": {
                            "total_batch_grams": 50,
                            "concentration_percent": 20,
                            "ingredients": [
                                {
                                    "name": "Iso E Super",
                                    "parts_per_thousand": 900,
                                    "dilution_percent": 100,
                                }
                            ],
                        },
                    },
                }
            )
            assert call_bad is not None
            self.assertTrue(call_bad["result"]["isError"])

            # KB search tool
            kb_call = server.handle(
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "tools/call",
                    "params": {
                        "name": "search_perfumery_kb",
                        "arguments": {"query": "54464-57-2", "limit": 3},
                    },
                }
            )
            assert kb_call is not None
            self.assertFalse(kb_call["result"]["isError"])
            kb_hits = json.loads(kb_call["result"]["content"][0]["text"])
            self.assertTrue(kb_hits["hits"])

            # Resources
            res_list = server.handle({"jsonrpc": "2.0", "id": 6, "method": "resources/list"})
            assert res_list is not None
            uris = {r["uri"] for r in res_list["result"]["resources"]}
            self.assertIn("le-nez://prompt/system", uris)
            self.assertIn("le-nez://kb/materials", uris)

            res_read = server.handle(
                {
                    "jsonrpc": "2.0",
                    "id": 7,
                    "method": "resources/read",
                    "params": {"uri": "le-nez://prompt/system"},
                }
            )
            assert res_read is not None
            self.assertIn("Le Nez", res_read["result"]["contents"][0]["text"])

            # Prompts
            prompts = server.handle({"jsonrpc": "2.0", "id": 8, "method": "prompts/list"})
            assert prompts is not None
            self.assertGreaterEqual(len(prompts["result"]["prompts"]), 5)

    def test_stdio_subprocess_roundtrip(self) -> None:
        with TemporaryDirectory() as folder:
            requests = (
                "\n".join(
                    [
                        json.dumps(
                            {
                                "jsonrpc": "2.0",
                                "id": 1,
                                "method": "initialize",
                                "params": {
                                    "protocolVersion": "2025-03-26",
                                    "capabilities": {},
                                    "clientInfo": {"name": "subprocess-test", "version": "1.0"},
                                },
                            }
                        ),
                        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
                        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping"}),
                        json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/list"}),
                    ]
                )
                + "\n"
            )
            proc = subprocess.run(
                [sys.executable, "-m", "le_nez", "mcp", "--home", folder],
                input=requests,
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            lines = [json.loads(line) for line in proc.stdout.strip().splitlines()]
            self.assertEqual([msg["id"] for msg in lines], [1, 2, 3])
            self.assertEqual(len(lines[2]["result"]["tools"]), 7)

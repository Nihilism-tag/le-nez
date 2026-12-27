import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from typing import Any, ClassVar
from unittest import TestCase

from le_nez import Lab
from le_nez.agent import LeNezAgent, OpenAICompatibleModel
from le_nez.network import post


class _MockOpenAIHandler(BaseHTTPRequestHandler):
    queued_replies: ClassVar[list[tuple[int, dict[str, Any]]]] = []
    recorded_requests: ClassVar[list[dict[str, Any]]] = []

    def log_message(self, format: str, *args: Any) -> None:
        return

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        self.__class__.recorded_requests.append({"path": self.path, "body": body})
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/v1/chat/completions")
            self.end_headers()
            return
        status, payload = self.__class__.queued_replies.pop(0)
        encoded = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)


class NetworkAndModelAdapterTest(TestCase):
    def setUp(self) -> None:
        _MockOpenAIHandler.queued_replies = []
        _MockOpenAIHandler.recorded_requests = []
        self.server = HTTPServer(("127.0.0.1", 0), _MockOpenAIHandler)
        self.port = self.server.server_port
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._stop_server)

    def _stop_server(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def test_network_guards_scheme_credentials_and_redirects(self) -> None:
        with self.assertRaises(ValueError):
            post("http://example.com/api", {"a": 1})
        with self.assertRaises(ValueError):
            post("https://user:pass@example.com/api", {"a": 1})
        with self.assertRaises(ValueError):
            post(f"http://127.0.0.1:{self.port}/redirect", {"a": 1})

        _MockOpenAIHandler.queued_replies = [(500, {"error": "boom"})]
        with self.assertRaises(ValueError) as ctx:
            post(f"http://127.0.0.1:{self.port}/v1/chat/completions", {"a": 1}, "secret-key")
        self.assertIn("HTTP 500", str(ctx.exception))
        self.assertNotIn("secret-key", str(ctx.exception))

    def test_openai_compatible_model_tool_loop_over_loopback(self) -> None:
        _MockOpenAIHandler.queued_replies = [
            (
                200,
                {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "",
                                "tool_calls": [
                                    {
                                        "id": "tc_1",
                                        "type": "function",
                                        "function": {
                                            "name": "calculate_formula_scaling",
                                            "arguments": json.dumps(
                                                {
                                                    "total_batch_grams": 50,
                                                    "concentration_percent": 20,
                                                    "ingredients": [
                                                        {
                                                            "name": "Iso E Super",
                                                            "parts_per_thousand": 1000,
                                                            "dilution_percent": 100,
                                                        }
                                                    ],
                                                }
                                            ),
                                        },
                                    }
                                ],
                            }
                        }
                    ]
                },
            ),
            (
                200,
                {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "已通过 OpenAI 兼容接口完成 50g EDP 换算：香精 10g，溶剂 40g。",
                            }
                        }
                    ]
                },
            ),
        ]
        with TemporaryDirectory() as folder:
            model = OpenAICompatibleModel(
                model="local-test-model",
                api_base=f"http://127.0.0.1:{self.port}/v1",
                api_key="",
            )
            agent = LeNezAgent(model=model, lab=Lab(Path(folder)))
            turn = agent.chat("换算 50g 20% 龙涎酮单方")
            self.assertEqual(len(turn.tool_events), 1)
            self.assertIn("香精 10g", turn.reply)
            self.assertEqual(len(_MockOpenAIHandler.recorded_requests), 2)
            self.assertEqual(_MockOpenAIHandler.recorded_requests[0]["body"]["temperature"], 0.65)
            self.assertEqual(_MockOpenAIHandler.recorded_requests[1]["body"]["temperature"], 0.2)

"""Zero-dependency MCP stdio server exposing Le Nez tools, KB resources, and prompts."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, TextIO

import simplejson as json

from . import TOOLS, Lab
from .agent import load_onboarding, load_system_prompt
from .common import dump
from .kb import KB_MODULES, KnowledgeBase

SUPPORTED_PROTOCOL_VERSIONS = (
    "2026-07-28",
    "2025-11-25",
    "2025-06-18",
    "2025-03-26",
    "2024-11-05",
)

_PORTABLE_KEYS = frozenset(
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

_KB_TOOL_SPEC: dict[str, Any] = {
    "name": "search_perfumery_kb",
    "description": (
        "检索 Le Nez 本地 6 大调香与供应链知识库"
        "（原料词典/IFRA指引/经典香基/排错FAQ/逆向工程INCI与Captives/中国NMPA与包材合规），"
        "支持 CAS 号与中英文关键词。"
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "检索关键词或 CAS 号，例如 '54464-57-2'、'玫瑰 化工感'、'NMPA 报送码'",
            },
            "module": {
                "type": "string",
                "enum": list(KB_MODULES),
                "description": "可选，限定单个知识库模块",
            },
            "limit": {
                "type": "integer",
                "description": "返回最大条数（1-20，默认 5）",
                "default": 5,
            },
        },
        "required": ["query"],
        "additionalProperties": False,
    },
}

SERVER_INSTRUCTIONS = (
    "Le Nez 调香实验室与商业供应链确定性工具集："
    "1) 复现商业香先调 search_perfume_intel 并严格区分【已证实证据】与【推演假设】，遇大厂专利分子调 lookup_ingredient_substitutes；"
    "2) 配方称重必须调 calculate_formula_scaling 且工作液份数之和严格等于 1000‰；"
    "3) IFRA 合规初筛调 check_ifra_compliance，未命中或无快照一律为 unknown，approved 恒为 false，不代表皮肤安全或上市放行；"
    "4) 寻源报价调 search_raw_material_suppliers（CAS 锚定与低于底价 30% 防伪拦截），商业核算调 generate_commercial_bom（须显式提供 density_g_ml 与 solvent）；"
    "5) 可调 search_perfumery_kb 或读取 le-nez://kb/* 资源查询 6 大调香知识库。"
)


def portable_schema(schema: dict[str, Any], defs: dict[str, Any] | None = None) -> dict[str, Any]:
    """Resolve internal $ref/#/$defs and project to the portable MCP JSON Schema subset."""
    root_defs = schema.get("$defs") if defs is None else defs
    if not isinstance(root_defs, dict):
        root_defs = {}

    if "$ref" in schema and isinstance(schema["$ref"], str):
        ref = schema["$ref"]
        if ref.startswith("#/$defs/"):
            target_name = ref[len("#/$defs/") :]
            target = root_defs.get(target_name)
            if isinstance(target, dict):
                return portable_schema(target, root_defs)

    out: dict[str, Any] = {}
    for key, value in schema.items():
        if key not in _PORTABLE_KEYS:
            continue
        if key == "properties" and isinstance(value, dict):
            out[key] = {
                prop: portable_schema(prop_schema, root_defs)
                for prop, prop_schema in value.items()
                if isinstance(prop_schema, dict)
            }
        elif key == "items" and isinstance(value, dict):
            out[key] = portable_schema(value, root_defs)
        elif key == "oneOf" and isinstance(value, list):
            out[key] = [
                portable_schema(branch, root_defs) for branch in value if isinstance(branch, dict)
            ]
        else:
            out[key] = value
    return out


class MCPServer:
    """In-process JSON-RPC 2.0 MCP handler for Le Nez."""

    def __init__(self, home: Path | str | None = None) -> None:
        self.lab = Lab(home)
        self.kb = KnowledgeBase()
        self._onboarding = load_onboarding()
        self._system_prompt = load_system_prompt()
        self._tools = self._build_tools()
        self._resources = self._build_resources()
        self._prompts = self._build_prompts()

    def _build_tools(self) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for spec in TOOLS.values():
            items.append(
                {
                    "name": spec["name"],
                    "description": spec["description"],
                    "inputSchema": portable_schema(spec["parameters"]),
                }
            )
        items.append(_KB_TOOL_SPEC)
        return items

    def _build_resources(self) -> list[dict[str, Any]]:
        resources: list[dict[str, Any]] = [
            {
                "uri": "le-nez://prompt/system",
                "name": "Le Nez v3.0 System Prompt",
                "description": "完整调香大师与商业供应链系统提示词（Tri-Track 与安全规则）",
                "mimeType": "text/markdown",
            }
        ]
        for module in KB_MODULES:
            data = self.kb.module_data(module)
            resources.append(
                {
                    "uri": f"le-nez://kb/{module}",
                    "name": f"Le Nez KB: {module}",
                    "description": str(data.get("title", module)),
                    "mimeType": "application/json",
                }
            )
        return resources

    def _build_prompts(self) -> list[dict[str, Any]]:
        prompts: list[dict[str, Any]] = [
            {
                "name": "le_nez_master_perfumer",
                "description": "加载 Le Nez v3.0 完整调香大师与供应链角色提示词",
                "arguments": [],
            }
        ]
        for starter in self._onboarding["conversation_starters"]:
            prompts.append(
                {
                    "name": f"starter_{starter['id']}",
                    "description": f"{starter['label']}（{starter['track']}）",
                    "arguments": [],
                }
            )
        return prompts

    @staticmethod
    def _ok(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    @staticmethod
    def _err(req_id: Any, code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}

    def handle(self, message: dict[str, Any]) -> dict[str, Any] | None:
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return self._err(None, -32600, "Invalid JSON-RPC 2.0 request")

        method = message.get("method")
        has_id = "id" in message
        req_id = message.get("id")
        raw_params = message.get("params")
        params: dict[str, Any] = raw_params if isinstance(raw_params, dict) else {}

        if not isinstance(method, str):
            return self._err(req_id, -32600, "Missing method") if has_id else None

        # Notifications carry no id and must not receive a response
        if not has_id:
            return None

        if method == "initialize":
            client_version = params.get("protocolVersion")
            negotiated = (
                client_version
                if isinstance(client_version, str) and client_version in SUPPORTED_PROTOCOL_VERSIONS
                else "2025-03-26"
            )
            return self._ok(
                req_id,
                {
                    "protocolVersion": negotiated,
                    "capabilities": {
                        "tools": {},
                        "resources": {},
                        "prompts": {},
                    },
                    "serverInfo": {"name": "le-nez", "version": "0.1.0"},
                    "instructions": SERVER_INSTRUCTIONS,
                },
            )

        if method == "ping":
            return self._ok(req_id, {})

        if method == "tools/list":
            return self._ok(req_id, {"tools": self._tools})

        if method == "tools/call":
            return self._handle_tool_call(req_id, params)

        if method == "resources/list":
            return self._ok(req_id, {"resources": self._resources})

        if method == "resources/read":
            return self._handle_resource_read(req_id, params)

        if method == "prompts/list":
            return self._ok(req_id, {"prompts": self._prompts})

        if method == "prompts/get":
            return self._handle_prompt_get(req_id, params)

        return self._err(req_id, -32601, f"Method not found: {method}")

    def _handle_tool_call(self, req_id: Any, params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        arguments = params.get("arguments")
        if not isinstance(name, str) or not name:
            return self._err(req_id, -32602, "Missing tool name")
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            return self._err(req_id, -32602, "Tool arguments must be an object")

        if name == "search_perfumery_kb":
            query = arguments.get("query")
            module = arguments.get("module")
            limit = arguments.get("limit", 5)
            if not isinstance(query, str) or not query.strip():
                return self._ok(
                    req_id,
                    {
                        "content": [{"type": "text", "text": dump({"error": "query is required"})}],
                        "isError": True,
                    },
                )
            if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 20:
                return self._ok(
                    req_id,
                    {
                        "content": [
                            {"type": "text", "text": dump({"error": "limit must be an int 1..20"})}
                        ],
                        "isError": True,
                    },
                )
            try:
                hits = self.kb.search(query, module=module, limit=limit)
            except ValueError as exc:
                return self._ok(
                    req_id,
                    {
                        "content": [{"type": "text", "text": dump({"error": str(exc)})}],
                        "isError": True,
                    },
                )
            return self._ok(
                req_id,
                {
                    "content": [
                        {
                            "type": "text",
                            "text": dump(
                                {"query": query, "module": module, "hits": hits}, indent=2
                            ),
                        }
                    ],
                    "isError": False,
                },
            )

        if name not in TOOLS:
            return self._err(req_id, -32602, f"Unknown tool: {name}")

        try:
            result = self.lab.call(name, arguments)
            return self._ok(
                req_id,
                {
                    "content": [{"type": "text", "text": dump(result, indent=2)}],
                    "isError": False,
                },
            )
        except ValueError as exc:
            return self._ok(
                req_id,
                {
                    "content": [{"type": "text", "text": dump({"error": str(exc)})}],
                    "isError": True,
                },
            )

    def _handle_resource_read(self, req_id: Any, params: dict[str, Any]) -> dict[str, Any]:
        uri = params.get("uri")
        if not isinstance(uri, str):
            return self._err(req_id, -32602, "Missing resource uri")
        if uri == "le-nez://prompt/system":
            return self._ok(
                req_id,
                {
                    "contents": [
                        {
                            "uri": uri,
                            "mimeType": "text/markdown",
                            "text": self._system_prompt,
                        }
                    ]
                },
            )
        if uri.startswith("le-nez://kb/"):
            module = uri[len("le-nez://kb/") :]
            if module in KB_MODULES:
                return self._ok(
                    req_id,
                    {
                        "contents": [
                            {
                                "uri": uri,
                                "mimeType": "application/json",
                                "text": dump(self.kb.module_data(module), indent=2),
                            }
                        ]
                    },
                )
        return self._err(req_id, -32602, f"Unknown resource URI: {uri}")

    def _handle_prompt_get(self, req_id: Any, params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        if name == "le_nez_master_perfumer":
            return self._ok(
                req_id,
                {
                    "description": "Le Nez v3.0 调香大师与商业供应链完整提示词",
                    "messages": [
                        {
                            "role": "user",
                            "content": {"type": "text", "text": self._system_prompt},
                        }
                    ],
                },
            )
        for starter in self._onboarding["conversation_starters"]:
            if name == f"starter_{starter['id']}":
                return self._ok(
                    req_id,
                    {
                        "description": starter["label"],
                        "messages": [
                            {
                                "role": "user",
                                "content": {"type": "text", "text": starter["prompt"]},
                            }
                        ],
                    },
                )
        return self._err(req_id, -32602, f"Unknown prompt: {name}")


def serve_stdio(
    home: Path | str | None = None,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
) -> int:
    """Run newline-delimited JSON-RPC 2.0 MCP server on stdio until EOF."""
    server = MCPServer(home=home)
    in_stream = stdin or sys.stdin
    out_stream = stdout or sys.stdout
    for raw_line in in_stream:
        line = raw_line.strip()
        if not line:
            continue
        try:
            message = json.loads(line, use_decimal=True)
        except ValueError:
            response: dict[str, Any] | None = server._err(None, -32700, "Parse error")
        else:
            response = server.handle(message)
        if response is not None:
            out_stream.write(dump(response) + "\n")
            out_stream.flush()
    return 0

"""Standalone Le Nez agent runtime: Tri-Track router, RAG injection, and tool loop."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import simplejson as json

from . import TOOLS, Lab
from .common import DATA, dump, load
from .kb import KnowledgeBase
from .network import post

PRECISION_TOOLS = frozenset(
    {
        "calculate_formula_scaling",
        "check_ifra_compliance",
        "search_raw_material_suppliers",
        "generate_commercial_bom",
    }
)

TRACK_KB_MODULES: dict[str, tuple[str, ...]] = {
    "track_a": ("materials", "accords", "ifra_guide"),
    "track_b": ("reverse", "materials", "troubleshooting"),
    "track_c": ("supply_chain", "materials", "ifra_guide"),
    "troubleshooting": ("troubleshooting", "materials", "ifra_guide"),
}

_TRACK_C_HINTS = (
    "bom",
    "cogs",
    "moq",
    "1688",
    "淘宝",
    "京东",
    "寻源",
    "供应链",
    "成本",
    "量产",
    "试产",
    "备案",
    "nmpa",
    "报送码",
    "采购",
)
_TRACK_B_HINTS = (
    "逆向",
    "复现",
    "拆解",
    "inci",
    "gc-ms",
    "gcms",
    "captive",
    "专利分子",
    "平替",
    "商业香",
    "santal",
    "复刻",
)
_TROUBLESHOOT_HINTS = (
    "太甜",
    "甜腻",
    "化工感",
    "酸味",
    "翻车",
    "排错",
    "修饰",
    "刺鼻",
    "吲哚",
    "留香短",
)
_SESSION_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def detect_track(text: str) -> str:
    lower = text.casefold()
    if any(k in lower for k in _TRACK_C_HINTS):
        return "track_c"
    if any(k in lower for k in _TRACK_B_HINTS):
        return "track_b"
    if any(k in lower for k in _TROUBLESHOOT_HINTS):
        return "troubleshooting"
    return "track_a"


def load_system_prompt() -> str:
    return (DATA / "prompt.md").read_text(encoding="utf-8").strip()


def load_onboarding() -> dict[str, Any]:
    return dict(load(DATA / "onboarding.json"))


def openai_tool_specs() -> list[dict[str, Any]]:
    return [{"type": "function", "function": spec} for spec in TOOLS.values()]


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class ModelReply:
    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)


class ModelAdapter(Protocol):
    def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        *,
        temperature: float,
        top_p: float,
        tool_choice: str,
    ) -> ModelReply: ...


@dataclass(frozen=True)
class AgentConfig:
    model: str = "gpt-4o"
    temperature: float = 0.65
    calculation_temperature: float = 0.2
    top_p: float = 0.9
    memory_turns: int = 15
    max_tool_rounds: int = 8
    rag_limit: int = 4

    @classmethod
    def from_env(cls) -> AgentConfig:
        defaults = load_onboarding()["defaults"]
        return cls(
            model=os.getenv("LE_NEZ_MODEL", "gpt-4o"),
            temperature=float(os.getenv("LE_NEZ_TEMPERATURE", str(defaults["temperature"]))),
            calculation_temperature=float(
                os.getenv("LE_NEZ_CALC_TEMPERATURE", str(defaults["calculation_temperature"]))
            ),
            top_p=float(os.getenv("LE_NEZ_TOP_P", str(defaults["top_p"]))),
            memory_turns=max(
                15,
                int(os.getenv("LE_NEZ_MEMORY_TURNS", str(defaults["memory_turns"]))),
            ),
            max_tool_rounds=int(os.getenv("LE_NEZ_MAX_TOOL_ROUNDS", "8")),
        )


class OpenAICompatibleModel:
    """Minimal OpenAI-compatible Chat Completions adapter over le_nez.network.post."""

    def __init__(
        self,
        model: str | None = None,
        api_base: str | None = None,
        api_key: str | None = None,
    ) -> None:
        self.model = model or os.getenv("LE_NEZ_MODEL", "gpt-4o")
        self.api_base = (
            api_base
            or os.getenv("LE_NEZ_API_BASE")
            or os.getenv("OPENAI_BASE_URL")
            or "https://api.openai.com/v1"
        ).rstrip("/")
        self.api_key = (
            api_key
            if api_key is not None
            else (os.getenv("LE_NEZ_API_KEY") or os.getenv("OPENAI_API_KEY") or "")
        )

    def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        *,
        temperature: float,
        top_p: float,
        tool_choice: str,
    ) -> ModelReply:
        url = f"{self.api_base}/chat/completions"
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "top_p": top_p,
        }
        if tools and tool_choice != "none":
            payload["tools"] = tools
            payload["tool_choice"] = tool_choice
        raw = post(url, payload, self.api_key)
        choices = raw.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ValueError("model response missing choices")
        msg = choices[0].get("message", {})
        content = msg.get("content") or ""
        calls: list[ToolCall] = []
        for idx, tc in enumerate(msg.get("tool_calls") or []):
            fn = tc.get("function") or {}
            raw_args = fn.get("arguments", "{}")
            if isinstance(raw_args, str):
                try:
                    parsed_args = json.loads(raw_args, use_decimal=True)
                except ValueError:
                    parsed_args = {"__parse_error__": raw_args}
            elif isinstance(raw_args, dict):
                parsed_args = raw_args
            else:
                parsed_args = {}
            if not isinstance(parsed_args, dict):
                parsed_args = {"__parse_error__": str(parsed_args)}
            calls.append(
                ToolCall(
                    id=str(tc.get("id") or f"call_{idx}"),
                    name=str(fn.get("name") or ""),
                    arguments=parsed_args,
                )
            )
        return ModelReply(content=str(content), tool_calls=calls)


@dataclass
class TurnRecord:
    track: str
    reply: str
    tool_events: list[dict[str, Any]]
    temperatures: list[float]
    kb_context: str


class LeNezAgent:
    """Stateful perfumery & supply-chain agent coordinating RAG, tools, and memory."""

    def __init__(
        self,
        model: ModelAdapter,
        lab: Lab | None = None,
        kb: KnowledgeBase | None = None,
        config: AgentConfig | None = None,
        system_prompt: str | None = None,
    ) -> None:
        self.model = model
        self.lab = lab or Lab()
        self.kb = kb or KnowledgeBase()
        self.config = config or AgentConfig()
        self.system_prompt = system_prompt or load_system_prompt()
        self.turns: list[list[dict[str, Any]]] = []
        self._tool_specs = openai_tool_specs()

    def _window_messages(self, kb_context: str) -> list[dict[str, Any]]:
        prompt = self.system_prompt
        if kb_context:
            prompt = f"{prompt}\n\n{kb_context}"
        messages: list[dict[str, Any]] = [{"role": "system", "content": prompt}]
        for turn in self.turns[-self.config.memory_turns :]:
            messages.extend(turn)
        return messages

    def chat(self, user_text: str) -> TurnRecord:
        text = user_text.strip()
        if not text:
            raise ValueError("user message must not be empty")
        track = detect_track(text)
        kb_context = self.kb.context_for(
            text,
            preferred_modules=TRACK_KB_MODULES.get(track),
            limit=self.config.rag_limit,
        )
        turn_messages: list[dict[str, Any]] = [{"role": "user", "content": text}]
        tool_events: list[dict[str, Any]] = []
        temperatures: list[float] = []
        precision_mode = track == "track_c"

        reply_text = ""
        for _ in range(self.config.max_tool_rounds):
            temp = (
                self.config.calculation_temperature if precision_mode else self.config.temperature
            )
            temperatures.append(temp)
            messages = self._window_messages(kb_context) + turn_messages
            reply = self.model.complete(
                messages,
                self._tool_specs,
                temperature=temp,
                top_p=self.config.top_p,
                tool_choice="auto",
            )
            if not reply.tool_calls:
                reply_text = reply.content
                turn_messages.append({"role": "assistant", "content": reply_text})
                break

            assistant_msg: dict[str, Any] = {
                "role": "assistant",
                "content": reply.content,
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.name,
                            "arguments": dump(tc.arguments),
                        },
                    }
                    for tc in reply.tool_calls
                ],
            }
            turn_messages.append(assistant_msg)

            for tc in reply.tool_calls:
                if tc.name in PRECISION_TOOLS:
                    precision_mode = True
                if "__parse_error__" in tc.arguments:
                    tool_payload: dict[str, Any] = {
                        "error": "invalid JSON arguments from model",
                        "raw": tc.arguments["__parse_error__"],
                    }
                    tool_events.append(
                        {"name": tc.name, "arguments": tc.arguments, "error": tool_payload["error"]}
                    )
                else:
                    try:
                        result = self.lab.call(tc.name, tc.arguments)
                        tool_payload = result
                        tool_events.append(
                            {"name": tc.name, "arguments": tc.arguments, "result": result}
                        )
                    except ValueError as exc:
                        tool_payload = {"error": str(exc)}
                        tool_events.append(
                            {"name": tc.name, "arguments": tc.arguments, "error": str(exc)}
                        )
                turn_messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "name": tc.name,
                        "content": dump(tool_payload),
                    }
                )
        else:
            temp = self.config.calculation_temperature
            temperatures.append(temp)
            messages = self._window_messages(kb_context) + turn_messages
            final_reply = self.model.complete(
                messages,
                [],
                temperature=temp,
                top_p=self.config.top_p,
                tool_choice="none",
            )
            reply_text = final_reply.content
            turn_messages.append({"role": "assistant", "content": reply_text})

        self.turns.append(turn_messages)
        if len(self.turns) > self.config.memory_turns:
            self.turns = self.turns[-self.config.memory_turns :]

        return TurnRecord(
            track=track,
            reply=reply_text,
            tool_events=tool_events,
            temperatures=temperatures,
            kb_context=kb_context,
        )

    def reset(self) -> None:
        self.turns.clear()

    def _session_path(self, name: str) -> Path:
        if not _SESSION_NAME_RE.fullmatch(name):
            raise ValueError("session name must match [A-Za-z0-9][A-Za-z0-9._-]{0,63}")
        sessions_dir = self.lab.home / "sessions"
        sessions_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        return sessions_dir / f"{name}.json"

    def save_session(self, name: str) -> Path:
        path = self._session_path(name)
        payload = {
            "version": "3.0",
            "memory_turns": self.config.memory_turns,
            "turns": self.turns,
        }
        path.write_text(dump(payload, indent=2) + "\n", encoding="utf-8")
        return path

    def load_session(self, name: str) -> None:
        path = self._session_path(name)
        if not path.is_file():
            raise ValueError(f"session not found: {name}")
        data = load(path)
        turns = data.get("turns")
        if not isinstance(turns, list):
            raise ValueError("corrupt session file")
        self.turns = turns[-self.config.memory_turns :]


def export_platform_bundle() -> dict[str, Any]:
    """Export prompt, defaults, onboarding, and tool schemas for external agent platforms."""
    onboarding = load_onboarding()
    return {
        "agent_name": onboarding["agent_name"],
        "version": onboarding["version"],
        "defaults": onboarding["defaults"],
        "system_prompt": load_system_prompt(),
        "welcome_message": onboarding["welcome_message"],
        "conversation_starters": onboarding["conversation_starters"],
        "tools": list(TOOLS.values()),
        "openai_tools": openai_tool_specs(),
        "kb_modules": KnowledgeBase().summary(),
    }

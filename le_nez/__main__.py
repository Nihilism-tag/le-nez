"""Command-line interface for Le Nez perfumery & supply-chain agent."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, TextIO
from urllib.parse import urlsplit

import simplejson as json

from . import TOOLS, Lab
from .agent import (
    AgentConfig,
    LeNezAgent,
    OpenAICompatibleModel,
    export_platform_bundle,
    load_onboarding,
    openai_tool_specs,
)
from .common import dump, load
from .kb import KnowledgeBase
from .mcp_server import serve_stdio
from .safety import import_overview


def _load_dotenv(path: Path | None = None) -> None:
    env_file = path or (Path.cwd() / ".env")
    if not env_file.is_file():
        return
    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _is_loopback(url: str) -> bool:
    parts = urlsplit(url)
    return parts.hostname in {"127.0.0.1", "localhost", "::1"}


def _print_starters(starters: list[dict[str, Any]]) -> None:
    print("\n快捷引导词（输入 /starter <编号> 直接触发）：")
    for idx, item in enumerate(starters, 1):
        print(f"  [{idx}] {item['label']}：{item['prompt']}")
    print()


def _run_chat(args: argparse.Namespace, stdin: TextIO) -> int:
    lab = Lab(args.home)
    kb = KnowledgeBase()
    config = AgentConfig.from_env()
    if args.model:
        config = AgentConfig(
            model=args.model,
            temperature=config.temperature,
            calculation_temperature=config.calculation_temperature,
            top_p=config.top_p,
            memory_turns=config.memory_turns,
            max_tool_rounds=config.max_tool_rounds,
            rag_limit=config.rag_limit,
        )
    model = OpenAICompatibleModel(
        model=config.model,
        api_base=args.api_base,
    )
    agent = LeNezAgent(model=model, lab=lab, kb=kb, config=config)
    if args.session:
        session_file = lab.home / "sessions" / f"{args.session}.json"
        if session_file.is_file():
            agent.load_session(args.session)
            print(f"[已恢复会话 '{args.session}'，保留 {len(agent.turns)} 轮历史]")

    onboarding = load_onboarding()
    starters: list[dict[str, Any]] = onboarding["conversation_starters"]
    print(f"=== Le Nez v{onboarding['version']} ===")
    print(onboarding["welcome_message"])
    _print_starters(starters)
    if not model.api_key and not _is_loopback(model.api_base):
        print(
            "[提示] 未检测到 LE_NEZ_API_KEY / OPENAI_API_KEY。"
            "在线对话前请配置 .env，或指向本地 Ollama（LE_NEZ_API_BASE=http://127.0.0.1:11434/v1）。"
            "离线命令 /kb、/tools、/starters、/help 可直接使用。"
        )
    print("输入 /help 查看命令，/quit 退出。")

    interactive = stdin.isatty()
    while True:
        try:
            if interactive:
                sys.stdout.write("\n你> ")
                sys.stdout.flush()
            raw = stdin.readline()
            if not raw:
                break
        except (EOFError, KeyboardInterrupt):
            print()
            break
        line = raw.strip()
        if not line:
            continue
        if line in {"/quit", "/exit"}:
            break
        if line == "/help":
            print(
                "命令列表：\n"
                "  /starters         查看 4 条快捷引导词\n"
                "  /starter <1-4>    发送对应引导词\n"
                "  /kb <关键词/CAS>  离线检索 6 大知识库\n"
                "  /tools            列出 6 个核心工具\n"
                "  /save <会话名>    保存当前多轮迭代记录\n"
                "  /load <会话名>    载入历史会话\n"
                "  /reset            清空当前对话记忆\n"
                "  /quit             退出"
            )
            continue
        if line == "/starters":
            _print_starters(starters)
            continue
        if line == "/tools":
            for name, spec in TOOLS.items():
                print(f"- {name}: {spec['description']}")
            continue
        if line == "/reset":
            agent.reset()
            print("[对话记忆已清空]")
            continue
        if line.startswith("/kb "):
            query = line[4:].strip()
            hits = kb.search(query, limit=5)
            if not hits:
                print("[知识库未命中相关条目]")
            else:
                for hit in hits:
                    print(f"- [{hit['module']}] {hit['title']}: {hit['content']}")
            continue
        if line.startswith("/save "):
            name = line[6:].strip()
            try:
                path = agent.save_session(name)
                print(f"[会话已保存至 {path}]")
            except ValueError as exc:
                print(f"[保存失败] {exc}")
            continue
        if line.startswith("/load "):
            name = line[6:].strip()
            try:
                agent.load_session(name)
                print(f"[已载入会话 '{name}'，当前 {len(agent.turns)} 轮]")
            except ValueError as exc:
                print(f"[载入失败] {exc}")
            continue
        if line.startswith("/starter "):
            idx_text = line[9:].strip()
            if not idx_text.isdigit() or not (1 <= int(idx_text) <= len(starters)):
                print(f"[无效编号] 请输入 1-{len(starters)}")
                continue
            line = starters[int(idx_text) - 1]["prompt"]
            print(f"[触发引导词] {line}")

        if not model.api_key and not _is_loopback(model.api_base):
            print("[未配置模型密钥] 请先设置 LE_NEZ_API_KEY 或切换本地模型接口后再发起对话。")
            continue
        try:
            turn = agent.chat(line)
        except ValueError as exc:
            print(f"[调用失败] {exc}")
            continue
        if args.show_tools and turn.tool_events:
            for ev in turn.tool_events:
                status = "error" if "error" in ev else "ok"
                print(f"  [tool:{ev['name']} -> {status}]")
        print(f"\nLe Nez ({turn.track})>\n{turn.reply}")
        if args.session:
            agent.save_session(args.session)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="le-nez",
        description="Le Nez — 调香大师、商业香逆向与供应链 BOM Agent CLI",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_chat = sub.add_parser("chat", help="启动交互式调香师对话 REPL")
    p_chat.add_argument("--home", help="本地工作目录（默认 LE_NEZ_HOME 或 ~/.le-nez）")
    p_chat.add_argument("--model", help="覆盖 LE_NEZ_MODEL")
    p_chat.add_argument("--api-base", help="覆盖 LE_NEZ_API_BASE（支持 OpenAI/DeepSeek/Ollama）")
    p_chat.add_argument("--session", help="自动载入并在每轮后保存的会话名")
    p_chat.add_argument("--show-tools", action="store_true", help="打印本轮调用的工具摘要")

    p_call = sub.add_parser("call", help="离线/确定性直接调用 6 个工具之一")
    p_call.add_argument("tool", choices=sorted(TOOLS))
    group = p_call.add_mutually_exclusive_group(required=True)
    group.add_argument("--json", dest="json_text", help="JSON 参数字符串")
    group.add_argument("--file", dest="json_file", help="JSON 参数文件路径")
    p_call.add_argument("--home", help="本地工作目录")

    p_tools = sub.add_parser("tools", help="查看 6 个核心工具定义")
    p_tools.add_argument("--json", action="store_true", help="以 OpenAI Function Calling JSON 输出")

    p_kb = sub.add_parser("kb", help="检索本地 6 大知识库模块")
    kb_sub = p_kb.add_subparsers(dest="kb_cmd", required=True)
    kb_sub.add_parser("list", help="列出 6 个知识库模块与条目数")
    p_kb_search = kb_sub.add_parser("search", help="按关键词或 CAS 号检索知识库")
    p_kb_search.add_argument("query", help="检索关键词或 CAS 号")
    p_kb_search.add_argument("--module", help="限定单个模块名")
    p_kb_search.add_argument("--limit", type=int, default=5, help="最大返回条数")

    p_ifra = sub.add_parser("import-ifra", help="导入官方 IFRA 51st Amendment Overview Excel")
    p_ifra.add_argument("xlsx_path", help="IFRA Overview .xlsx 文件路径")
    p_ifra.add_argument("--source", default="IFRA Standards, 51st Amendment", help="快照来源标注")
    p_ifra.add_argument("--home", help="本地工作目录")

    p_export = sub.add_parser("export-config", help="导出 Dify/Coze/OpenAI 兼容配置包 JSON")
    p_export.add_argument("--output", help="写入文件路径（省略则打印到标准输出）")

    p_info = sub.add_parser("info", help="查看 Le Nez 运行状态与本地快照信息")
    p_info.add_argument("--home", help="本地工作目录")

    p_mcp = sub.add_parser("mcp", help="以标准 stdio MCP Server 模式运行（兼容 Hermes / DSH）")
    p_mcp.add_argument("--home", help="本地工作目录（默认 LE_NEZ_HOME 或 ~/.le-nez）")

    return parser


def main(argv: Sequence[str] | None = None, stdin: TextIO | None = None) -> int:
    _load_dotenv()
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.command == "chat":
        return _run_chat(args, stdin or sys.stdin)

    if args.command == "mcp":
        return serve_stdio(home=args.home)

    if args.command == "tools":
        if args.json:
            print(dump(openai_tool_specs(), indent=2))
        else:
            for name, spec in TOOLS.items():
                print(f"{name}\n  {spec['description']}")
        return 0

    if args.command == "call":
        lab = Lab(args.home)
        if args.json_file:
            payload = load(Path(args.json_file))
        else:
            payload = json.loads(args.json_text, use_decimal=True)
        result = lab.call(args.tool, payload)
        print(dump(result, indent=2))
        return 0

    if args.command == "kb":
        kb = KnowledgeBase()
        if args.kb_cmd == "list":
            print(dump(kb.summary(), indent=2))
            return 0
        hits = kb.search(args.query, module=args.module, limit=args.limit)
        print(dump(hits, indent=2))
        return 0

    if args.command == "import-ifra":
        lab = Lab(args.home)
        report = import_overview(Path(args.xlsx_path), lab.home, args.source)
        summary = {
            "saved_to": str(lab.home / "ifra.json"),
            "source": report["source"],
            "rules_count": len(report["rules"]),
            "unindexed_count": len(report["unindexed"]),
        }
        print(dump(summary, indent=2))
        return 0

    if args.command == "export-config":
        bundle = export_platform_bundle()
        rendered = dump(bundle, indent=2) + "\n"
        if args.output:
            out_path = Path(args.output)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(rendered, encoding="utf-8")
            print(f"Exported platform config bundle to {out_path}")
        else:
            print(rendered, end="")
        return 0

    if args.command == "info":
        lab = Lab(args.home)
        kb = KnowledgeBase()
        ifra_path = lab.home / "ifra.json"
        ifra_source = load(ifra_path).get("source") if ifra_path.is_file() else None
        config = AgentConfig.from_env()
        info = {
            "agent_name": "Le Nez",
            "version": "3.0",
            "home": str(lab.home),
            "ifra_loaded": ifra_path.is_file(),
            "ifra_source": ifra_source,
            "tools": sorted(TOOLS),
            "kb_modules": kb.summary(),
            "model": config.model,
            "api_base": os.getenv("LE_NEZ_API_BASE")
            or os.getenv("OPENAI_BASE_URL")
            or "https://api.openai.com/v1",
            "api_key_configured": bool(os.getenv("LE_NEZ_API_KEY") or os.getenv("OPENAI_API_KEY")),
        }
        print(dump(info, indent=2))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())

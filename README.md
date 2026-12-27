# Le Nez — 调香大师与商业供应链 AI Agent 架构（v3.0）

**Le Nez** 是一个面向独立调香、商业香逆向研究与香氛商业化落地的本地优先（Local-First）Python AI Agent 架构。它将感官创香推理与确定性化学/供应链计算解耦：大语言模型负责意象解码、骨架推演与多轮 Mod 迭代，所有精密称重（Decimal 精确运算）、CAS 校验、IFRA 保守初筛、防伪低价拦截与商业 BOM/COGS 核算均由可审计的本地工具执行。

## 核心三轨闭环（Tri-Track Architecture）

```text
User Input (CLI / Python API)
       │
       ▼
┌──────────────────────────────────────────────────────────┐
│ LeNezAgent (le_nez/agent.py)                             │
│  • Tri-Track Router (Track A / Track B / Track C / FAQ)  │
│  • Dynamic Temperature (0.65 creative ↔ 0.2 precision)   │
│  • Sliding Memory Window (>= 15 turns + session JSON)    │
│  • Local 6-Module RAG Context Injection (le_nez/kb.py)   │
└──────────────┬───────────────────────────┬───────────────┘
               │ OpenAI-compatible API     │ Strict JSON Schema
               ▼                           ▼
   OpenAICompatibleModel             Lab Tool Engine (6 Tools)
  (OpenAI/DeepSeek/Ollama)     ┌───────────────────────────────┐
                               │ 1. search_perfume_intel       │
                               │ 2. lookup_ingredient_substitutes
                               │ 3. calculate_formula_scaling  │
                               │ 4. check_ifra_compliance      │
                               │ 5. search_raw_material_suppliers
                               │ 6. generate_commercial_bom    │
                               └───────────────────────────────┘
```

1. **Track A — 通感原创调香**：情绪/场景解码 → 香调金字塔 → 严格 `1000‰` 工作液换算（精确区分有效活性物与预稀释载体）→ IFRA 4/10A/12 类保守初筛 → Mod 1 / Mod 2 多轮试香迭代。
2. **Track B — 商业香逆向复现**：垂直检索路由（香调/INCI 致敏原/公开 GC-MS 线索/调香师特征），严格区分【可溯源证据】与【未验证检索线索 / 配方推演】，提供大厂 Captives（如 Akigalawood、Georgywood、Mahonial）的公开原料替代假设。
3. **Track C — 商业供应链与 BOM 设计**：CAS 校验位锚定、资质凭证校验（COA / SDS / MSDS / IFRA）、低于经核验市场底价 30% 自动触发 `suspected_adulteration` 掺假拦截，并精确分离**单瓶理论消耗（COGS）**与**按整包/MOQ 采购的首批现金流及呆滞余料（Idle Inventory）**。

## 6 大结构化知识库（`le_nez/data/kb/`）

| 模块 | 文件 | 内容 |
| :--- | :--- | :--- |
| Module 1 | `materials.json` | 32 种核心天然与合成香料词典（所有 CAS 号经校验位验证，含稀释度与高造假标记） |
| Module 2 | `ifra_guide.json` | IFRA 51st Amendment 类别指引（Cat 4 / 10A / 12）、光敏 FCF/BF 规范与官方快照导入指南 |
| Module 3 | `accords.json` | 经典香基骨架库（Cologne / Fougère / Chypre / Amber / Grojsman 等） |
| Module 4 | `troubleshooting.json` | 调香排错 FAQ（压制玫瑰甜腻化工感、白花吲哚平衡、溶剂选型、A/B 双纸 15m/2h/6h 试香法） |
| Module 5 | `reverse.json` | 5A INCI 致敏原反推对照表 + 5B Captives / 稀缺天然原料替代推演库 |
| Module 6 | `supply_chain.json` | 中国商业供应链库（高造假黑名单、NMPA 备案与报送码、危化品乙醇与 FEA15 包材损耗） |

## 快速安装

要求 Python `>= 3.9`：

```bash
git clone https://github.com/Nihilism-tag/le-nez.git
cd le-nez
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

如需连接 OpenAI、DeepSeek、OpenRouter 或本地 Ollama，复制 `.env.example` 为 `.env` 并填写配置：

```bash
cp .env.example .env
```

本地 Ollama 示例（无需 API Key）：

```bash
LE_NEZ_API_BASE=http://127.0.0.1:11434/v1 \
LE_NEZ_MODEL=qwen2.5:14b \
le-nez chat --show-tools
```

## CLI 用法

```bash
# 查看运行状态、本地快照与知识库统计
le-nez info

# 查看 6 个核心工具（加 --json 导出 OpenAI Function Calling Schema）
le-nez tools
le-nez tools --json

# 离线检索 6 大知识库（支持 CAS 号与中英文）
le-nez kb list
le-nez kb search 54464-57-2
le-nez kb search "玫瑰 甜腻 化工感" --module troubleshooting

# 直接调用确定性计算工具
le-nez call calculate_formula_scaling --file examples/scaling.sample.json
le-nez call generate_commercial_bom --file examples/scenario.json

# 导入官方 IFRA 51st Amendment Overview 表格到本地 LE_NEZ_HOME/ifra.json
le-nez import-ifra /path/to/ifra-51st-amendment-ifra-standards-overview.xlsx

# 启动交互式调香师对话（支持 /starters, /starter 1-4, /kb, /tools, /save, /load）
le-nez chat --session project-pine --show-tools

# 导出完整配置包（System Prompt + 参数 + 工具 Schema + 引导词，可直接导入 Dify / Coze / Assistants）
le-nez export-config --output le-nez-bundle.json

# 以标准 stdio MCP Server 模式运行（零额外依赖，暴露 7 个工具 + 7 个知识库/提示词资源 + 5 个 Prompt）
le-nez mcp
```

## MCP 模式部署（Hermes Agent & DeepSeek Harness Profile）

`le-nez mcp` 实现了零第三方依赖的标准 JSON-RPC 2.0 stdio MCP Server：
- **7 个工具**：全部 6 个核心确定性工具 + `search_perfumery_kb`（6 大知识库检索），`inputSchema` 自动展开 `$ref` 并投影到可移植 JSON Schema 子集，兼容 Hermes、DSH（`assertSupportedJsonSchema`）、Claude Desktop、Cursor 等主流客户端；服务端内部仍保留完整 Draft 2020-12 强校验。
- **7 个 MCP Resources**：`le-nez://prompt/system` 与 `le-nez://kb/{materials,ifra_guide,accords,troubleshooting,reverse,supply_chain}`。
- **5 个 MCP Prompts**：`le_nez_master_perfumer` + 4 条三轨快捷引导词。

### 接入 Hermes Agent（独立 Profile）

```bash
# 1. 创建独立 le-nez profile（隔离 SOUL.md 与工具配置，不改动默认 profile）
hermes profile create le-nez --no-alias --description "Le Nez — 调香大师、商业香逆向与商业供应链 AI Agent"

# 2. 将 Le Nez v3.0 系统提示词写入 ~/.hermes/profiles/le-nez/SOUL.md
cp le_nez/data/prompt.md ~/.hermes/profiles/le-nez/SOUL.md

# 3. 挂载 stdio MCP Server 并验收工具发现
hermes -p le-nez mcp add le-nez --command /path/to/le-nez --args mcp
hermes -p le-nez mcp test le-nez

# 4. 启动独立调香师会话
hermes -p le-nez
```

### 接入 DeepSeek Harness（DSH 独立 Profile）

DSH 内置 `@deepseek-ai/dsh-mcp-client` 与 `@deepseek-ai/dsh-agent-preset`，可在独立 profile 中直接挂载 `le-nez mcp` 并将 `Le Nez` 设为默认 Agent Preset（工具自动命名为 `mcp__le_nez__*`）：

```bash
# 1. 从内置 web 模板派生独立 profile
dsh le-nez --from-default-profile web --dump-config > /dev/null

# 2. 复制示例 patch 并把 /path/to/le-nez 替换为本机 le-nez 路径
cp examples/profiles/dsh-cordis.patch.example.yml ~/.dsh/profiles/le-nez/cordis.patch.yml

# 3. 启动 Le Nez 专属 DSH Web 界面
dsh le-nez
```

## Python API 示例

```python
from le_nez import Lab
from le_nez.agent import AgentConfig, LeNezAgent, OpenAICompatibleModel
from le_nez.kb import KnowledgeBase

# 1. 直接调用确定性实验室工具
lab = Lab()
result = lab.call(
    "calculate_formula_scaling",
    {
        "total_batch_grams": 50,
        "concentration_percent": 20,
        "ingredients": [
            {"name": "Iso E Super", "parts_per_thousand": 800, "dilution_percent": 100},
            {"name": "Ambroxan 10%", "parts_per_thousand": 200, "dilution_percent": 10},
        ],
    },
)

# 2. 启动完整 Agent（自动接入 6 工具 + 6 模块知识库 + 15 轮记忆窗口）
agent = LeNezAgent(
    model=OpenAICompatibleModel(),
    lab=lab,
    kb=KnowledgeBase(),
    config=AgentConfig.from_env(),
)
turn = agent.chat("帮我设计一支“暴雨前的松林与潮湿岩壁”主题的 EDP 配方，需符合 IFRA 4 类标准。")
print(turn.track, turn.reply)
```

## 合规与安全设计原则

- **IFRA 保守初筛，绝不冒充放行**：本仓库不捆绑第三方版权表格，也绝不把“未命中 CAS”当成“安全通过”。导入官方 IFRA 51st Amendment Overview 表格后，`check_ifra_compliance` 按同分异构体合并核算成品质量占比，未识别项一律归入 `unknown`，且 `approved` 恒为 `false`，不可替代正式毒理评估与持证香精厂的 IFRA 证书。
- **防伪低价拦截器**：`search_raw_material_suppliers` 仅允许经过人工复核（`reviewed: true`）、未过期且具备必索文档（COA / SDS 或 MSDS / IFRA）的报价进入候选列表；若单价低于同稀释度基准底价的 `30%`，强制拒绝录入并在 `warnings` / `rejected` 中标注 `suspected_adulteration`。
- **精确数值与网络边界**：全部配比与金额运算采用 `Decimal`（48 位精度上下文），拒绝 NaN/Inf/布尔值混入；网络层禁用重定向、拒绝非 HTTPS 远端地址，并对本地 loopback（`127.0.0.1` / `localhost`）自动绕过系统 HTTP 代理以兼容本机 Ollama。

## 开发与测试

```bash
pip install -e . ruff mypy build types-simplejson types-jsonschema
ruff check le_nez tests
mypy le_nez tests
python -W error::ResourceWarning -m unittest discover -s tests -v
python -m build
```

## License

[MIT](LICENSE)

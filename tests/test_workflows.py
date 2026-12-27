from decimal import Decimal as D
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest import TestCase

from le_nez import Lab
from le_nez.common import dump
from le_nez.kb import KnowledgeBase


class ScriptedModel:
    """Deterministic ModelAdapter seam for end-to-end Tri-Track workflow tests."""

    def __init__(self, script: list[Any]) -> None:
        self._script = list(script)
        self.calls: list[dict[str, Any]] = []

    def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        *,
        temperature: float,
        top_p: float,
        tool_choice: str,
    ) -> Any:
        self.calls.append(
            {
                "messages": list(messages),
                "tools": list(tools),
                "temperature": temperature,
                "top_p": top_p,
                "tool_choice": tool_choice,
            }
        )
        if not self._script:
            raise AssertionError("ScriptedModel ran out of scripted replies")
        item = self._script.pop(0)
        return item(messages) if callable(item) else item


class TriTrackWorkflowTest(TestCase):
    def setUp(self) -> None:
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.lab = Lab(self.home)
        self.kb = KnowledgeBase()
        # Seed a test IFRA snapshot in isolated home
        rules = [
            {
                "id": "IFRA_STD_068",
                "cas": ["54464-57-2", "54464-59-4"],
                "type": "RESTRICTION",
                "limits": {"4": D(20)},
            },
            {
                "id": "IFRA_STD_023",
                "cas": ["91-64-5"],
                "type": "RESTRICTION",
                "limits": {"4": D("1.5")},
            },
        ]
        (self.home / "ifra.json").write_text(
            dump({"source": "test-ifra-51", "rules": rules}),
            encoding="utf-8",
        )

    def test_track_a_original_formulation_and_mod_iteration(self) -> None:
        from le_nez.agent import AgentConfig, LeNezAgent, ModelReply, ToolCall

        model = ScriptedModel(
            [
                ModelReply(
                    content="",
                    tool_calls=[
                        ToolCall(
                            id="call_scale_1",
                            name="calculate_formula_scaling",
                            arguments={
                                "total_batch_grams": 50,
                                "concentration_percent": 20,
                                "ingredients": [
                                    {
                                        "name": "Iso E Super",
                                        "parts_per_thousand": 500,
                                        "dilution_percent": 100,
                                    },
                                    {
                                        "name": "Cedarwood Virginia Oil",
                                        "parts_per_thousand": 300,
                                        "dilution_percent": 100,
                                    },
                                    {
                                        "name": "Vetiver Oil",
                                        "parts_per_thousand": 150,
                                        "dilution_percent": 100,
                                    },
                                    {
                                        "name": "Violet Leaf Absolute (1%)",
                                        "parts_per_thousand": 50,
                                        "dilution_percent": 1,
                                    },
                                ],
                            },
                        ),
                        ToolCall(
                            id="call_ifra_1",
                            name="check_ifra_compliance",
                            arguments={
                                "ifra_category": "Cat_4_Fine_Fragrance",
                                "concentration_percent": 20,
                                "restricted_materials": [
                                    {"cas_or_name": "54464-57-2", "percent_in_oil": 50},
                                ],
                            },
                        ),
                    ],
                ),
                ModelReply(
                    content="Mod 1 已完成称重换算（总香精 10g，溶剂 40g）与 IFRA 4 类保守初筛。",
                    tool_calls=[],
                ),
                ModelReply(
                    content="已基于 Mod 1 试香反馈生成 Mod 2：下调紫罗兰叶并微调雪松比例。",
                    tool_calls=[],
                ),
            ]
        )
        agent = LeNezAgent(model=model, lab=self.lab, kb=self.kb, config=AgentConfig())

        r1 = agent.chat(
            "帮我设计一支“暴雨前的松林与潮湿岩壁”主题的 EDP 配方，偏冷冽木质调，需符合 IFRA 4 类标准。"
        )
        self.assertEqual(r1.track, "track_a")
        self.assertEqual(r1.temperatures, [0.65, 0.2])
        self.assertEqual(
            [e["name"] for e in r1.tool_events],
            ["calculate_formula_scaling", "check_ifra_compliance"],
        )
        self.assertEqual(r1.tool_events[0]["result"]["solvent_g"], D(40))
        self.assertEqual(r1.tool_events[1]["result"]["checks"][0]["status"], "within_numeric_limit")
        self.assertIn("Knowledge Base", r1.kb_context)

        r2 = agent.chat("试香后觉得紫罗兰叶青味略重，帮我迭代 Mod 2。")
        self.assertIn("Mod 2", r2.reply)
        self.assertEqual(len(agent.turns), 2)

    def test_track_b_reverse_engineering_pipeline(self) -> None:
        from le_nez.agent import LeNezAgent, ModelReply, ToolCall

        model = ScriptedModel(
            [
                ModelReply(
                    content="",
                    tool_calls=[
                        ToolCall(
                            id="call_intel",
                            name="search_perfume_intel",
                            arguments={
                                "perfume_name": "Le Labo Santal 33",
                                "search_focus": ["notes_and_reviews", "inci_ingredients"],
                            },
                        ),
                        ToolCall(
                            id="call_sub",
                            name="lookup_ingredient_substitutes",
                            arguments={
                                "target_ingredient": "Akigalawood",
                                "constraint": "captive_replacement",
                            },
                        ),
                    ],
                ),
                ModelReply(
                    content="【已检索证实的线索】来自官网描述与 INCI；【Le Nez 的专业推演】已给出公开原料 Mod 1 与 15m/2h/6h A/B 试香方案。",
                    tool_calls=[],
                ),
            ]
        )
        agent = LeNezAgent(model=model, lab=self.lab, kb=self.kb)
        r = agent.chat(
            "帮我检索资料并拆解 Le Labo Santal 33 的骨架结构，给出一份市售公开原料可复现的 Mod 1 配方。"
        )
        self.assertEqual(r.track, "track_b")
        self.assertEqual(len(r.tool_events), 2)
        self.assertEqual(len(r.tool_events[0]["result"]["evidence"]), 2)
        self.assertTrue(r.tool_events[1]["result"]["hypotheses"])
        self.assertFalse(r.tool_events[1]["result"]["verified_safe"])

    def test_track_c_commercial_sourcing_adulteration_and_bom(self) -> None:
        from le_nez.agent import LeNezAgent, ModelReply, ToolCall

        quotes = [
            {
                "name": "龙涎酮 Iso E Super",
                "cas_number": "54464-57-2",
                "platform": "1688",
                "sourcing_stage": "commercial_bulk",
                "docs": ["COA", "MSDS", "IFRA"],
                "moq_grams": 500,
                "pack_grams": 500,
                "dilution_percent": 100,
                "source": "verified-test",
                "valid_until": "2099-01-01",
                "reviewed": True,
                "unit_price_cny_per_kg": 370,
            },
            {
                "name": "龙涎酮 Iso E Super",
                "cas_number": "54464-57-2",
                "platform": "1688",
                "sourcing_stage": "commercial_bulk",
                "docs": ["COA", "MSDS", "IFRA"],
                "moq_grams": 500,
                "pack_grams": 500,
                "dilution_percent": 100,
                "source": "lowball-test",
                "valid_until": "2099-01-01",
                "reviewed": True,
                "unit_price_cny_per_kg": 40,
            },
        ]
        floors = [
            {
                "name": "龙涎酮 Iso E Super",
                "cas_number": "54464-57-2",
                "dilution_percent": 100,
                "cny_per_kg": 300,
                "source": "bench-test",
                "valid_until": "2099-01-01",
            }
        ]
        (self.home / "quotes.json").write_text(dump(quotes), encoding="utf-8")
        (self.home / "floors.json").write_text(dump(floors), encoding="utf-8")

        model = ScriptedModel(
            [
                ModelReply(
                    content="",
                    tool_calls=[
                        ToolCall(
                            id="call_sup",
                            name="search_raw_material_suppliers",
                            arguments={
                                "material_name": "龙涎酮 Iso E Super",
                                "cas_number": "54464-57-2",
                                "platforms": ["1688"],
                                "sourcing_stage": "commercial_bulk",
                                "require_compliance_docs": True,
                            },
                        )
                    ],
                ),
                ModelReply(
                    content="",
                    tool_calls=[
                        ToolCall(
                            id="call_bom",
                            name="generate_commercial_bom",
                            arguments={
                                "bottle_volume_ml": 50,
                                "density_g_ml": 0.94,
                                "concentration_percent": 20,
                                "production_units": 200,
                                "waste_rate_percent": 6,
                                "packaging_unit_cost_cny": 8,
                                "sourced_materials": [
                                    {
                                        "name": "龙涎酮 Iso E Super",
                                        "cas_number": "54464-57-2",
                                        "parts_per_thousand": 1000,
                                        "unit_price_cny_per_kg": 370,
                                        "moq_grams": 500,
                                        "pack_grams": 500,
                                        "platform": "1688",
                                    }
                                ],
                                "solvent": {
                                    "name": "95% 化妆品级变性乙醇",
                                    "cas_number": "64-17-5",
                                    "unit_price_cny_per_kg": 25,
                                    "moq_grams": 5000,
                                    "pack_grams": 5000,
                                    "platform": "chemical_b2b",
                                },
                            },
                        )
                    ],
                ),
                ModelReply(
                    content="已完成 200 瓶 50ml EDP 商业 BOM 核算，已拦截疑似低价掺假报价。",
                    tool_calls=[],
                ),
            ]
        )
        agent = LeNezAgent(model=model, lab=self.lab, kb=self.kb)
        r = agent.chat(
            "把这份 50ml EDP（浓度 20%）配方，按 200 瓶小批量商业试产做一套 1688 寻源方案与单瓶 BOM 成本核算。"
        )
        self.assertEqual(r.track, "track_c")
        self.assertEqual(r.temperatures, [0.2, 0.2, 0.2])
        self.assertIn("suspected_adulteration", r.tool_events[0]["result"]["warnings"])
        self.assertEqual(len(r.tool_events[0]["result"]["offers"]), 1)
        self.assertEqual(r.tool_events[1]["result"]["gross_g"], D(10000))
        self.assertEqual(r.tool_events[1]["result"]["liquid_per_bottle_cny"], D("4.7"))
        self.assertEqual(r.tool_events[1]["result"]["cogs_cny"], D("12.7"))

    def test_tool_validation_recovery_and_15_turn_window_and_session(self) -> None:
        from le_nez.agent import AgentConfig, LeNezAgent, ModelReply, ToolCall

        # Test tool validation error recovery (900‰ -> corrected to 1000‰)
        recovery_model = ScriptedModel(
            [
                ModelReply(
                    content="",
                    tool_calls=[
                        ToolCall(
                            id="bad_sum",
                            name="calculate_formula_scaling",
                            arguments={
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
                        )
                    ],
                ),
                ModelReply(
                    content="",
                    tool_calls=[
                        ToolCall(
                            id="fixed_sum",
                            name="calculate_formula_scaling",
                            arguments={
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
                        )
                    ],
                ),
                ModelReply(content="已修正为 1000‰ 并完成换算。", tool_calls=[]),
            ]
        )
        agent = LeNezAgent(
            model=recovery_model, lab=self.lab, kb=self.kb, config=AgentConfig(memory_turns=15)
        )
        res = agent.chat("帮我换算 50g 20% 配方")
        self.assertIn("error", res.tool_events[0])
        self.assertEqual(res.tool_events[1]["result"]["concentrate_g"], D(10))

        # Test >= 15 turn window retention and session persistence
        many_model = ScriptedModel(
            [ModelReply(content=f"reply-{i}", tool_calls=[]) for i in range(18)]
        )
        long_agent = LeNezAgent(
            model=many_model, lab=self.lab, kb=self.kb, config=AgentConfig(memory_turns=15)
        )
        for i in range(18):
            long_agent.chat(f"turn-{i}")
        self.assertEqual(len(long_agent.turns), 15)
        self.assertEqual(long_agent.turns[0][0]["content"], "turn-3")

        saved = long_agent.save_session("mod-session-1")
        self.assertTrue(saved.is_file())
        reloaded = LeNezAgent(model=ScriptedModel([]), lab=self.lab, kb=self.kb)
        reloaded.load_session("mod-session-1")
        self.assertEqual(len(reloaded.turns), 15)
        self.assertEqual(reloaded.turns[-1][-1]["content"], "reply-17")

        with self.assertRaises(ValueError):
            long_agent.save_session("../escape")

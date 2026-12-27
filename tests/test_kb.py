from unittest import TestCase


class KnowledgeBaseTest(TestCase):
    def test_six_modules_and_cas_integrity(self):
        from le_nez.common import cas
        from le_nez.kb import KnowledgeBase

        kb = KnowledgeBase()
        expected = {
            "materials",
            "ifra_guide",
            "accords",
            "troubleshooting",
            "reverse",
            "supply_chain",
        }
        self.assertEqual(set(kb.modules()), expected)
        materials = kb.module_data("materials")
        self.assertGreaterEqual(len(materials["items"]), 20)
        for item in materials["items"]:
            cas(item["cas_number"])

    def test_retrieval_hits_by_cas_cn_and_module(self):
        from le_nez.kb import KnowledgeBase

        kb = KnowledgeBase()
        by_cas = kb.search("54464-57-2")
        self.assertTrue(by_cas)
        self.assertEqual(by_cas[0]["module"], "materials")
        self.assertIn("Iso E Super", by_cas[0]["title"])

        trouble = kb.search("玫瑰 甜腻 化工感", module="troubleshooting")
        self.assertTrue(trouble)
        self.assertEqual(trouble[0]["module"], "troubleshooting")

        nmpa = kb.search("NMPA 备案 报送码", module="supply_chain")
        self.assertTrue(nmpa)
        self.assertEqual(nmpa[0]["module"], "supply_chain")

        accord = kb.search("Grojsman")
        self.assertTrue(accord)
        self.assertEqual(accord[0]["module"], "accords")

    def test_context_for_prompt_injection_is_bounded(self):
        from le_nez.kb import KnowledgeBase

        kb = KnowledgeBase()
        ctx = kb.context_for("暴雨前的松林 佛手柑 雪松", limit=3)
        self.assertIn("Knowledge Base", ctx)
        self.assertLessEqual(len(ctx), 4000)

"""行业知识底座:结构约束与注入行为。

这一层存在的意义是让 420 名"行业专家"真的有行业口径,而不是通用顾问换了称呼。
因此最重要的一条纪律必须由测试守住:**参考区间必须带来源、适用范围与时点**——
手册自己就写着"禁止无来源行业基准",知识底座绝不能反过来把没出处的数字喂进去。
"""
import glob
import json
import os
import re
import tempfile
import unittest

from app import industryknowledge

KNOWLEDGE_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data", "industry_knowledge",
)


def _files():
    return sorted(glob.glob(os.path.join(KNOWLEDGE_DIR, "*.json")))


class KnowledgeFileContractTests(unittest.TestCase):
    """落库的每份行业资料都要满足同一份契约。"""

    @classmethod
    def setUpClass(cls):
        cls.docs = []
        for path in _files():
            with open(path, encoding="utf-8") as handle:
                cls.docs.append((os.path.basename(path), json.load(handle)))

    def test_every_industry_department_has_knowledge(self):
        """有产业部就该有对应的行业底座,否则那个行业的员工仍是通用顾问。"""
        from app import departments

        dept_keys = {d.get("key") for d in departments.list_depts()}
        known = {doc.get("key") for _name, doc in self.docs}
        missing = sorted(k for k in dept_keys if k and k not in known)
        self.assertEqual([], missing, f"这些行业还没有知识底座: {missing}")

    def test_required_sections_are_present(self):
        for name, doc in self.docs:
            with self.subTest(file=name):
                self.assertTrue(doc.get("key"), "缺少 key")
                self.assertTrue(doc.get("name"), "缺少行业名")
                for section in ("metrics", "glossary", "compliance", "pitfalls"):
                    self.assertIsInstance(
                        doc.get(section), list, f"{section} 必须是数组"
                    )
                    self.assertTrue(doc.get(section), f"{section} 不能为空")

    def test_metrics_carry_formulas(self):
        """指标是确定性知识,必须给出可复算的公式,否则等于没说。"""
        for name, doc in self.docs:
            for metric in doc.get("metrics") or []:
                with self.subTest(file=name, metric=metric.get("name")):
                    self.assertTrue(metric.get("name"))
                    self.assertTrue(
                        metric.get("formula"),
                        "指标必须带计算公式",
                    )

    def test_every_benchmark_is_sourced(self):
        """核心纪律:没有来源/适用范围/时点的参考值,一条都不许进提示词。"""
        offenders = []
        for name, doc in self.docs:
            for bench in doc.get("benchmarks") or []:
                for field in ("metric", "range", "source", "scope", "as_of"):
                    if not str(bench.get(field) or "").strip():
                        offenders.append(
                            f"{name}: {bench.get('metric') or bench} 缺少 {field}"
                        )
        self.assertEqual([], offenders, "存在无出处的行业基准值")

    def test_benchmarks_do_not_claim_false_precision(self):
        """参考值应是区间或带限定的量级,不该是一个赤裸的精确数。"""
        offenders = []
        for name, doc in self.docs:
            for bench in doc.get("benchmarks") or []:
                text = str(bench.get("range") or "")
                looks_like_range = any(
                    mark in text
                    for mark in ("-", "~", "–", "—", "至", "约", "%", "以上",
                                 "以下", "左右", "不等", "区间", "起")
                )
                if not looks_like_range:
                    offenders.append(f"{name}: {bench.get('metric')} = {text}")
        self.assertEqual([], offenders, "参考值应表达为区间/量级而非精确点值")

    def test_compliance_entries_are_dated(self):
        """法规会修订:引用前必须知道资料是什么时候查的。"""
        for name, doc in self.docs:
            for item in doc.get("compliance") or []:
                with self.subTest(file=name, rule=item.get("name")):
                    self.assertTrue(item.get("name"))
                    self.assertTrue(item.get("requirement"))
                    self.assertTrue(item.get("as_of"), "合规条目必须标注时点")


class KnowledgeBlockTests(unittest.TestCase):
    """注入逻辑本身:相关性挑选、体量上限、纪律说明。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.old_config = industryknowledge.CONFIG_DIR
        self.old_legacy = industryknowledge.LEGACY_DIR
        industryknowledge.CONFIG_DIR = os.path.join(self.tmp.name, "absent")
        industryknowledge.LEGACY_DIR = self.tmp.name
        industryknowledge.reset_cache()

        def _restore():
            industryknowledge.CONFIG_DIR = self.old_config
            industryknowledge.LEGACY_DIR = self.old_legacy
            industryknowledge.reset_cache()

        self.addCleanup(_restore)

    def _write(self, doc):
        path = os.path.join(self.tmp.name, f"{doc['key']}.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(doc, handle, ensure_ascii=False)
        industryknowledge.reset_cache()

    def _sample(self):
        return {
            "key": "demo", "name": "样例行业",
            "metrics": [
                {"name": "坪效", "formula": "销售额 ÷ 营业面积",
                 "why": "衡量空间产出", "trap": "面积口径要统一"},
                {"name": "客单价", "formula": "销售额 ÷ 交易笔数",
                 "why": "衡量单次消费", "trap": "含退货要剔除"},
            ],
            "benchmarks": [
                {"metric": "坪效", "range": "1-2 万元/㎡/年",
                 "source": "某某报告", "scope": "一线城市", "as_of": "2025"},
            ],
            "glossary": [
                {"term": "坪效", "meaning": "每平方米产出"},
                {"term": "动线", "meaning": "顾客行走路径"},
            ],
            "practices": ["温层管理是本行业独有的"],
            "compliance": [
                {"name": "食品经营许可证", "requirement": "持证经营",
                 "as_of": "2026-07"},
            ],
            "pitfalls": ["盲目扩张导致现金流断裂"],
        }

    def test_missing_industry_injects_nothing(self):
        self.assertEqual("", industryknowledge.block_for("nope", "任意岗位"))

    def test_block_contains_discipline_and_sections(self):
        self._write(self._sample())
        block = industryknowledge.block_for("demo", "坪效 选址 单店模型")

        self.assertIn("样例行业", block)
        self.assertIn("以老板的数据为准", block)
        self.assertIn("销售额 ÷ 营业面积", block)
        self.assertIn("食品经营许可证", block)

    def test_benchmarks_always_carry_source_and_scope_in_prompt(self):
        """注入到提示词里也必须带着出处,否则模型会当成自己的结论写出去。"""
        self._write(self._sample())
        block = industryknowledge.block_for("demo", "坪效")

        self.assertIn("来源:某某报告", block)
        self.assertIn("适用:一线城市", block)
        self.assertIn("2025", block)

    def test_relevance_selection_prefers_matching_entries(self):
        doc = self._sample()
        doc["metrics"] = [
            {"name": f"无关指标{i}", "formula": f"公式{i}", "why": "", "trap": ""}
            for i in range(20)
        ] + [{"name": "库存周转天数", "formula": "平均库存 ÷ 日均销货成本",
              "why": "", "trap": ""}]
        self._write(doc)

        block = industryknowledge.block_for("demo", "库存周转与补货计划")
        self.assertIn("库存周转天数", block)

    def test_block_is_size_bounded(self):
        doc = self._sample()
        doc["metrics"] = [
            {"name": f"指标{i}", "formula": "公式" * 200, "why": "", "trap": ""}
            for i in range(50)
        ]
        self._write(doc)

        block = industryknowledge.block_for("demo", "指标")
        self.assertLess(
            len(block),
            industryknowledge.MAX_BLOCK_CHARS + 600,
            "知识块不能挤掉岗位手册与老板任务书",
        )

    def test_corrupt_file_does_not_break_other_industries(self):
        self._write(self._sample())
        with open(os.path.join(self.tmp.name, "broken.json"), "w",
                  encoding="utf-8") as handle:
            handle.write("{not json")
        industryknowledge.reset_cache()

        self.assertTrue(industryknowledge.block_for("demo", "坪效"))
        self.assertEqual("", industryknowledge.block_for("broken", "坪效"))


class PlaybookTests(unittest.TestCase):
    """实战方法论:总方法论每个员工都带,其余按岗位挑;餐饮按一线顾问打法升级。"""

    def setUp(self):
        industryknowledge.reset_cache()

    def tearDown(self):
        industryknowledge.reset_cache()

    def test_playbooks_are_well_formed(self):
        for path in _files():
            doc = json.load(open(path, encoding="utf-8"))
            books = doc.get("playbooks") or []
            self.assertLessEqual(sum(1 for b in books if b.get("core")), 1, path)
            for book in books:
                self.assertTrue(book.get("name"), path)
                self.assertGreaterEqual(len(book.get("steps") or []), 3, book.get("name"))
                self.assertTrue(book.get("core") or book.get("keywords"), book.get("name"))

    def _block(self, idx):
        from app import departments
        e = departments.specialists()[idx]
        return industryknowledge.block_for("restaurant", " ".join(
            str(x) for x in (e.get("name"), e.get("group"), e.get("duty"), e.get("desc")) if x),
            e.get("key", ""))

    def test_restaurant_roles_get_matching_playbooks(self):
        cases = {3001: "包房经营", 108: "菜品结构与大小份设计", 146: "外卖与团购", 144: "企微私域",
                 3002: "日薪日效与千分制考核", 154: "周会月会复盘"}
        for idx, playbook in cases.items():
            block = self._block(idx)
            self.assertIn("经营落地四步闭环", block, idx)   # 总方法论人人都带
            self.assertIn("▶ " + playbook, block, idx)
            self.assertLess(len(block), industryknowledge.MAX_BLOCK_CHARS + 600)

    def test_room_and_performance_work_only_goes_to_their_owners(self):
        """包房和绩效两块活只派给新来的两位专岗(3001/3002)，其他员工只标注转交、不分摊。"""
        for idx in (135, 101, 133):
            block = self._block(idx)
            self.assertNotIn("▶ 包房经营", block, idx)
        for idx in (149, 136, 154):
            block = self._block(idx)
            self.assertNotIn("▶ 日薪日效与千分制考核", block, idx)
            self.assertIn("交给「门店绩效考核官」", block, idx)
        self.assertIn("交给「包房经营经理」", self._block(135))

    def test_restaurant_outputs_must_end_in_trackable_actions(self):
        block = self._block(154)
        self.assertIn("负责人", block)
        self.assertIn("追踪", block)
        self.assertIn("一店三效", json.dumps(industryknowledge.get("restaurant"), ensure_ascii=False))

    def test_text_items_rank_by_role_but_keep_filling(self):
        items = ["通用要点甲", "包房要前置预订", "通用要点乙"]
        picked = industryknowledge._rank_text(items, industryknowledge._terms("包房预订"), 2)
        self.assertEqual(["包房要前置预订", "通用要点甲"], picked)


class SpecialistPromptInjectionTests(unittest.TestCase):
    """端到端:专家的 system 提示里应当出现本行业的口径。"""

    def test_specialist_system_prompt_carries_industry_knowledge(self):
        from app import departments

        if not _files():
            self.skipTest("尚未落地行业知识资料")

        specialists = departments.specialists()
        target = None
        for idx, employee in sorted(specialists.items()):
            if employee.get("dept_key") and industryknowledge.get(
                employee["dept_key"]
            ):
                target = employee
                break
        self.assertIsNotNone(target, "找不到带知识底座的专家")

        bundle = departments.build_task_prompt(
            target, {"direction": "帮我看看这个月的经营"},
            skills_text="", knowledge_text="", caps=[],
        )
        self.assertIn("行业知识底座", bundle.system)
        # 老板的任务书仍然只在 user 侧,知识底座不得把业务数据提升为 system。
        self.assertIn("帮我看看这个月的经营", bundle.user)
        self.assertNotIn("帮我看看这个月的经营", bundle.system)
        # 缓存契约：知识底座按任务方向召回、随任务变化，必须位于全部稳定
        # 段（身份/手册/交付规则）之后，否则跨任务字节级稳定前缀被拦腰
        # 截断，供应商自动前缀缓存永远无法命中。
        self.assertLess(
            bundle.system.index("【交付规则】"),
            bundle.system.index("行业知识底座"),
        )


BATCH1_CARD_KEYS = (
    "16-food-hygiene-prerequisite-programs", "17-haccp-plan-builder",
    "18-time-temperature-control", "19-sanitation-ssop",
    "20-employee-health-hygiene", "21-cross-contamination-allergen-control",
    "22-supplier-receiving-compliance", "23-traceability-recall",
    "24-food-safety-audit-capa", "25-supplier-sourcing-approval",
    "26-purchase-spec-bid-comparison", "27-demand-forecast-replenishment",
    "28-receiving-storage-fefo", "29-inventory-variance-waste",
    "30-prep-plan-batch-production", "31-central-kitchen-cold-chain",
)


class RoleCardTests(unittest.TestCase):
    """岗位深挖卡:一人一张,只给本人;方法论按 for_roles 对口,不再靠词面猜。"""

    def setUp(self):
        industryknowledge.reset_cache()

    def tearDown(self):
        industryknowledge.reset_cache()

    def _restaurant(self):
        from app import departments
        return {
            e["key"]: e for e in departments.specialists().values()
            if e.get("dept_key") == "restaurant"
        }

    def _block(self, key):
        e = self._restaurant()[key]
        return industryknowledge.block_for("restaurant", " ".join(
            str(x) for x in (e.get("name"), e.get("group"), e.get("duty"), e.get("desc")) if x),
            key)

    def test_cards_are_complete_and_fit_the_budget(self):
        cards = industryknowledge.get("restaurant").get("role_cards") or {}
        roster = self._restaurant()
        for key in BATCH1_CARD_KEYS:
            card = cards.get(key)
            self.assertIsInstance(card, dict, key)
            self.assertIn(key, roster, key)
            self.assertGreaterEqual(len(card.get("frames") or []), 3, key)
            self.assertGreaterEqual(len(card.get("ask") or []), 3, key)
            self.assertGreaterEqual(len(card.get("deliverable") or []), 3, key)
            self.assertTrue(card.get("terms"), key)
            self.assertTrue(card.get("redlines"), key)
            self.assertTrue(str(card.get("example") or "").strip(), key)
            # 交付物里至少有一张带列的表,不能只写名词
            self.assertTrue(any("｜" in row for row in card["deliverable"]), key)
            # 示例里的金额、比例、温度一律用〔〕占位,不放无来源的真实数值
            bare = re.sub(r"〔[^〕]*〕", "", card["example"])
            self.assertIsNone(re.search(r"\d\s*(%|元|℃|°)", bare), key)
            text = industryknowledge.role_card_text(card)
            self.assertTrue(text, key)
            self.assertLessEqual(len(text), industryknowledge.MAX_CARD_CHARS, key)
        for key in cards:
            self.assertIn(key, roster, f"深挖卡指向不存在的员工 {key}")

    def test_card_only_goes_to_its_owner(self):
        mine = self._block("17-haccp-plan-builder")
        self.assertIn("岗位深挖卡", mine)
        self.assertIn("关键控制点计划表", mine)
        other = self._block("18-time-temperature-control")
        self.assertNotIn("关键控制点计划表", other)
        self.assertIn("温控风险清单", other)
        self.assertNotIn("岗位深挖卡", self._block("40-restaurant-brand-voice-menu-copy"))

    def test_card_survives_truncation_and_block_stays_bounded(self):
        for key in BATCH1_CARD_KEYS:
            block = self._block(key)
            self.assertIn("待老板补充", block, key)
            self.assertLess(len(block), industryknowledge.MAX_BLOCK_CHARS + 600, key)

    def test_ask_list_becomes_a_to_supply_list_not_a_conversation(self):
        text = industryknowledge.role_card_text({"ask": ["问一", "问二"]})
        self.assertIn("待老板补充", text)
        self.assertIn("正文先按显著标注的假设做完", text)

    def test_oversized_or_malformed_card_is_dropped(self):
        self.assertEqual("", industryknowledge.role_card_text({}))
        self.assertEqual("", industryknowledge.role_card_text({"frames": "不是列表"}))
        huge = {"frames": ["很长" * 900]}
        self.assertEqual("", industryknowledge.role_card_text(huge))

    def test_playbooks_match_the_department_not_word_overlap(self):
        """改前:HACCP 岗拿到一店三效、时间温度岗拿到企微私域。改后按部门对口。"""
        expected = {
            "17-haccp-plan-builder": "食安日管控、周排查、月调度",
            "18-time-temperature-control": "食安日管控、周排查、月调度",
            "27-demand-forecast-replenishment": "订货、验收、盘点三本账闭环",
            "50-prime-cost-unit-pnl": "单店利润表逐行归因",
            "04-site-selection-lease-model": "开店筹备：先算账再签约再倒排",
            "34-kitchen-station-expediting-flow": "高峰保障：餐前备、餐中控、餐后盘",
            "55-multi-store-sop-benchmarking": "多店复制：样板店到巡店闭环",
            "45-promotion-economics-experiment": "活动与促销先算账",
        }
        for key, book in expected.items():
            block = self._block(key)
            self.assertIn("▶ " + book, block, key)
        for key in ("17-haccp-plan-builder", "18-time-temperature-control",
                    "19-sanitation-ssop", "22-supplier-receiving-compliance"):
            block = self._block(key)
            self.assertNotIn("▶ 一店三效诊断", block, key)
            self.assertNotIn("▶ 企微私域", block, key)
            self.assertNotIn("▶ 菜品结构与大小份设计", block, key)

    def test_every_restaurant_role_has_a_matched_playbook(self):
        data = industryknowledge.get("restaurant")
        assigned = {}
        for book in data.get("playbooks") or []:
            self.assertFalse(book.get("for_roles") and book.get("owners"), book["name"])
            for key in book.get("for_roles") or []:
                assigned.setdefault(key, []).append(book["name"])
        owners = {k for b in data["playbooks"] for k in b.get("owners") or []}
        for key in self._restaurant():
            self.assertTrue(key in assigned or key in owners, key)
            # 总方法论 1 套 + 对口最多 2 套,不超过注入上限
            self.assertLessEqual(len(assigned.get(key, [])),
                                 industryknowledge.MAX_PLAYBOOKS - 1, key)


if __name__ == "__main__":
    unittest.main()

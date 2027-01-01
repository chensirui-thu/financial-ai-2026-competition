# -*- coding: utf-8 -*-
"""tests/test_l3_discipline.py — L3 判据层依赖纪律静态扫描

L3 铁律（说明书 §2.4 / 架构文档 §3.5）：
  1. 纯 Python 不调 LLM：禁 openai/requests/llm 引用；
  2. 依赖方向：只准 import 标准库 / L0 / L2 / L3 内部——
     禁 skills 间互相 import（接力棒由状态机转手）、禁 orchestrator/states；
  3. 无随机源、无 I/O 副作用（读 L1 配置除外——声明式外置的合法读）；
  4. Skill 互不 import 验证：L3 内部模块间的 import 只允许指向 _base
     （公共底座），出现 skill→skill import 即违规。

运行：venv\\Scripts\\python tests\\test_l3_discipline.py（exit 0 = 全过）
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
L3_DIR = os.path.join(ROOT, "项目", "L3")

results = []


def chk(name, fn):
    try:
        fn()
        results.append(("PASS", name))
    except Exception as e:
        results.append(("FAIL", f"{name}: {type(e).__name__}: {str(e)[:200]}"))


SKILL_FILES = [
    "shock_transform", "bargaining_power", "pass_through", "feedback_loop",
    "boundary_checks", "cost_structure", "horizon_layer",
    "firm_heterogeneity", "profit_cashflow_div", "nonrecurring_items",
    "historical_analogy",
]


def t_files():
    expected = set(SKILL_FILES) | {"__init__", "_base"}
    actual = {os.path.splitext(f)[0] for f in os.listdir(L3_DIR) if f.endswith(".py")}
    assert actual == expected, f"L3 文件集不符: 多 {actual-expected} / 少 {expected-actual}"


def t_no_upstream():
    pat = re.compile(
        r"^\s*(?:import|from)\s+(orchestrator|states|validators|report|prompts|llm)\b",
        re.MULTILINE)
    for fn in os.listdir(L3_DIR):
        if not fn.endswith(".py"):
            continue
        src = open(os.path.join(L3_DIR, fn), encoding="utf-8").read()
        m = pat.search(src)
        assert m is None, f"{fn} 引用上层: {m.group(0)!r}"


def t_no_cross_skill_import():
    """Skill 之间互不 import：只允许 from L3._base / from L3 import <自身>。"""
    for skill in SKILL_FILES:
        src = open(os.path.join(L3_DIR, f"{skill}.py"), encoding="utf-8").read()
        for m in re.finditer(r"^\s*from\s+L3[\.\w]*\s+import\s+(.+)$", src, re.MULTILINE):
            target = m.group(1).strip()
            # 合法：from L3._base import ...；from L3 import 本模块符号（罕见但合法）
            if "L3._base" in m.group(0):
                continue
            for sym in target.split(","):
                sym = sym.strip().split(" as ")[0]
                if sym in SKILL_FILES and sym != skill:
                    raise AssertionError(
                        f"{skill}.py import 了兄弟 Skill {sym}（接力棒由状态机转手）")
        # import L3.xxx 形式
        for m in re.finditer(r"^\s*import\s+L3\.(\w+)", src, re.MULTILINE):
            mod = m.group(1)
            assert mod in ("_base",) or mod == skill, \
                f"{skill}.py import 了兄弟模块 L3.{mod}"


def t_no_llm_no_net_no_random():
    for fn in os.listdir(L3_DIR):
        if not fn.endswith(".py"):
            continue
        src = open(os.path.join(L3_DIR, fn), encoding="utf-8").read()
        assert "openai" not in src, f"{fn}: openai"
        assert "requests" not in src, f"{fn}: requests"
        assert "random" not in src, f"{fn}: random（可复现红线）"
        assert "time.time" not in src and "datetime.now" not in src, \
            f"{fn}: 隐式时间（可复现红线——时间须显式传入）"


def t_imports_whitelist():
    allow = re.compile(
        r"^\s*(?:from|import)\s+"
        r"(?:L0|L2|L3|__future__|dataclasses|typing|enum|yaml|os|re|math|statistics)\b")
    for fn in os.listdir(L3_DIR):
        if not fn.endswith(".py"):
            continue
        for line in open(os.path.join(L3_DIR, fn), encoding="utf-8").read().splitlines():
            ls = line.strip()
            if ls.startswith(("import ", "from ")):
                assert allow.match(line), f"{fn} 非白名单 import: {ls!r}"


def t_base_has_skillresult():
    sys.path.insert(0, os.path.join(ROOT, "项目"))
    from L3._base import SkillResult, load_thresholds, band_by_value, degrade_confidence
    from L0.enums import Confidence
    sr = SkillResult(result=1, formula="f", assumptions=("a",),
                     evidence_ids=("E001",), confidence=Confidence.MID)
    assert sr.assumptions == ("a",)
    # 降级链：HIGH→MID→LOW
    assert degrade_confidence(Confidence.HIGH) == Confidence.MID
    assert degrade_confidence(Confidence.MID) == Confidence.LOW
    assert degrade_confidence(Confidence.LOW) == Confidence.LOW


chk("L3 12 文件齐备（11判据+_base）", t_files)
chk("无上层模块引用", t_no_upstream)
chk("Skill 互不 import（只准 _base）", t_no_cross_skill_import)
chk("无 LLM/联网/随机/隐式时间", t_no_llm_no_net_no_random)
chk("import 白名单", t_imports_whitelist)
chk("_base 五件套与降级链", t_base_has_skillresult)

fails = [n for s, n in results if s == "FAIL"]
for s, n in results:
    print(s, n)
print(f"TOTAL: {len(results)}  FAIL: {len(fails)}")
sys.exit(1 if fails else 0)

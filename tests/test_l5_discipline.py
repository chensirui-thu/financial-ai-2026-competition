# -*- coding: utf-8 -*-
"""tests/test_l5_discipline.py — L5 编排层依赖纪律静态扫描

L5 铁律（说明书 §2.6 / 架构文档 §3.7）：
  1. **案例解耦执法（本次新增，赛后生产的关键保险）**：
     L5 源码禁止出现任何具体环节 id 字面量（seg_ 前缀）——
     有色/汽车/钢铁/地产等新链接入时 L5 代码零改；
  2. 依赖白名单：只准 import L0/L2/L3/L4/L5 与标准库
     （状态可调下层，下层绝不反向）；
  3. 三段式结构：每个状态文件含确定性段注释与 StepResult 组装；
  4. 时间显式：L5 源码不得调用 datetime.now()/time.time()（可复现红线，
     时间戳由 Pipeline(now=…) 显式传入）；
  5. states 不得 import 兄弟状态（跨步交接只走 Context）。

运行：venv\\Scripts\\python tests\\test_l5_discipline.py（exit 0 = 全过）
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
L5_DIR = os.path.join(ROOT, "项目", "L5")

results = []


def chk(name, fn):
    try:
        fn()
        results.append(("PASS", name))
    except Exception as e:
        results.append(("FAIL", f"{name}: {type(e).__name__}: {str(e)[:200]}"))


STATE_FILES = [
    "s0_event_parse.py", "s1_shock_quantify.py", "s2_chain_locate.py",
    "s3_evidence.py", "s4_conduction.py", "s5_quantify.py",
    "s6_validate.py", "s7_report.py",
]
EXPECTED_FILES = set(STATE_FILES) | {
    "__init__.py", "base.py", "registry.py", "prompts_builtin.py", "display.py",
}


def t_files():
    actual = {f for f in os.listdir(L5_DIR) if f.endswith(".py")}
    assert actual == EXPECTED_FILES, \
        f"L5 文件集不符: 多 {actual - EXPECTED_FILES} / 少 {EXPECTED_FILES - actual}"


def t_no_case_literals():
    """案例解耦执法：L5 禁止环节 id 字面量（字符串/注释中的 seg_xxx）。

    只拦带引号的字符串字面量与注释——属性访问（x.seg_id）与类型注解
    不是案例绑定。测试代码自身（tests/）不受此限（fixture 需要）。
    """
    str_pat = re.compile(r"[\"']\s*seg_[a-z][\w]*\s*[\"']")
    comment_pat = re.compile(r"#.*\bseg_[a-z]")
    for fn in os.listdir(L5_DIR):
        if not fn.endswith(".py"):
            continue
        src = open(os.path.join(L5_DIR, fn), encoding="utf-8").read()
        hits = []
        for m in str_pat.finditer(src):
            hits.append(m.group(0)[:50])
        for m in comment_pat.finditer(src):
            hits.append(m.group(0)[:50])
        # 白名单：seg_unspecified 是骨架占位符（非案例环节，允许）
        hits = [h for h in hits if "seg_unspecified" not in h]
        # 只拦"像真实环节 id"的短字符串（如 seg_polysilicon）；
        # 说明性文字里的泛称（seg_id / seg_xxx 之类）不算案例绑定
        import re as _re
        hits = [h for h in hits if not _re.search(r"seg_(id|xxx|unspecified)", h)]
        assert not hits, f"{fn} 出现案例环节字面量: {hits[:3]}"


def t_imports_whitelist():
    allow = re.compile(
        r"^\s*(?:from|import)\s+"
        r"(?:L0|L1|L2|L3|L4|L5|__future__|dataclasses|typing|enum|"
        r"os|re|json|time|datetime|collections)\b")
    for fn in os.listdir(L5_DIR):
        if not fn.endswith(".py"):
            continue
        for line in open(os.path.join(L5_DIR, fn), encoding="utf-8").read().splitlines():
            ls = line.strip()
            if ls.startswith(("import ", "from ")):
                assert allow.match(line), f"{fn} 非白名单 import: {ls!r}"


def t_no_implicit_time():
    for fn in os.listdir(L5_DIR):
        if not fn.endswith(".py"):
            continue
        src = open(os.path.join(L5_DIR, fn), encoding="utf-8").read()
        assert "datetime.now" not in src, f"{fn}: 隐式当前时间"
        assert "time.time()" not in src, f"{fn}: 隐式时钟"


def t_states_no_cross_import():
    """状态互不 import：跨步交接只走 Context（base 除外）。"""
    for fn in STATE_FILES:
        src = open(os.path.join(L5_DIR, fn), encoding="utf-8").read()
        for m in re.finditer(r"^\s*from\s+L5\.(\w+)\s+import", src, re.MULTILINE):
            mod = m.group(1)
            assert mod in ("base", "display"), \
                f"{fn} import 了兄弟模块 L5.{mod}（交接走 Context）"


def t_three_stage_structure():
    """三段式：状态文件必须含 ①确定性段标记与 StepResult 组装。"""
    for fn in STATE_FILES:
        src = open(os.path.join(L5_DIR, fn), encoding="utf-8").read()
        assert "确定性" in src, f"{fn} 缺三段式标记（①确定性段）"
        assert "StepResult(" in src, f"{fn} 缺 StepResult 组装（③段）"


def t_prompts_all_narrative_only():
    """内联提示词全部 narrative_only（allow_numbers=False 默认）。

    2026-09-26 起提示词含八步叙述 + 八章正文（s7_ch2…s7_ch8），
    断言改为"八步键是子集 + 全部 narrative_only"（不再精确等值）。
    """
    sys.path.insert(0, os.path.join(ROOT, "项目"))
    from L5.prompts_builtin import build_builtin_registry, STEP_PROMPT_NAMES
    reg = build_builtin_registry()
    missing = set(STEP_PROMPT_NAMES.values()) - set(reg.names())
    assert not missing, f"八步提示词缺失: {missing}"
    # 八章正文提示词齐备（s7_ch2…s7_ch8）
    for no in range(2, 9):
        assert f"s7_ch{no}" in reg.names(), f"缺章节提示词 s7_ch{no}"
    for name in reg.names():
        spec = reg.get(name)
        assert spec.allow_numbers is False, f"{name} 必须 allow_numbers=False"
        assert "narrative" in spec.response_schema


chk("L5 13 文件齐备（base/registry/prompts/8 states）", t_files)
chk("案例解耦：零 seg_ 字面量（新链零改代码）", t_no_case_literals)
chk("import 白名单（L0-L5+标准库）", t_imports_whitelist)
chk("时间显式（无 datetime.now/time.time）", t_no_implicit_time)
chk("状态互不 import（交接走 Context）", t_states_no_cross_import)
chk("三段式结构标记齐备", t_three_stage_structure)
chk("提示词全 narrative_only（八步+八章）", t_prompts_all_narrative_only)

fails = [n for s, n in results if s == "FAIL"]
for s, n in results:
    print(s, n)
print(f"TOTAL: {len(results)}  FAIL: {len(fails)}")
sys.exit(1 if fails else 0)

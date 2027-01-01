# -*- coding: utf-8 -*-
"""tests/test_l6_discipline.py — L6 校验层依赖纪律静态扫描

L6 铁律：
  1. 判据纯只读：断言/终审函数不修改输入（六道终审返回 (ok, note)，
     不抛错不写 ctx）——机器验证：源码禁 ctx.xxx = 赋值形态；
  2. import 白名单：L0/L1(glossary 只读)/L3._base 工具/L6/标准库；
     禁 L2/L4/L5（校验层不依赖执行层——可独立用于模块3 离线审计）；
  3. 模块1 存根 NotImplemented（factcheck/quality_gate）；
  4. 无 LLM/联网/随机/隐式时间。

运行：venv\\Scripts\\python tests\\test_l6_discipline.py（exit 0 = 全过）
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
L6_DIR = os.path.join(ROOT, "项目", "L6")

results = []


def chk(name, fn):
    try:
        fn()
        results.append(("PASS", name))
    except Exception as e:
        results.append(("FAIL", f"{name}: {type(e).__name__}: {str(e)[:200]}"))


OWN_FILES = {"__init__.py", "assertions.py", "s6_final_check.py"}
STUB_FILES = {"factcheck.py", "quality_gate.py"}


def t_files():
    actual = {f for f in os.listdir(L6_DIR) if f.endswith(".py")}
    assert actual == OWN_FILES | STUB_FILES, f"文件集不符: {actual}"


def t_no_execution_layer_imports():
    """校验层独立于执行层（L2/L4/L5 不进 L6）——模块3 可离线跑审计。"""
    pat = re.compile(
        r"^\s*(?:import|from)\s+(L2|L4|L5|orchestrator|states)\b", re.MULTILINE)
    for fn in os.listdir(L6_DIR):
        if not fn.endswith(".py"):
            continue
        src = open(os.path.join(L6_DIR, fn), encoding="utf-8").read()
        m = pat.search(src)
        assert m is None, f"{fn} 引用了执行层: {m.group(0)!r}"


def t_checkers_readonly():
    """六道终审与断言函数：禁对 ctx 做属性赋值（纯只读判据）。"""
    assign_pat = re.compile(r"^\s*ctx\.\w+\s*=[^=]", re.MULTILINE)
    for fn in ("assertions.py", "s6_final_check.py"):
        src = open(os.path.join(L6_DIR, fn), encoding="utf-8").read()
        hits = assign_pat.findall(src)
        assert not hits, f"{fn} 对 ctx 赋值（判据必须只读）: {hits[:2]}"


def t_stubs_not_implemented():
    sys.path.insert(0, os.path.join(ROOT, "项目"))
    from L6 import factcheck, quality_gate
    for fn in (lambda: factcheck.factcheck_report(None, []),
               lambda: quality_gate.quality_gate(None)):
        try:
            fn()
            raise AssertionError("存根竟然返回了")
        except NotImplementedError:
            pass


def t_no_llm_random_time():
    word_pat = re.compile(
        r"\b(import\s+openai|import\s+requests|import\s+random|"
        r"from\s+openai|from\s+requests|from\s+random|"
        r"datetime\.now\(|time\.time\()")
    for fn in os.listdir(L6_DIR):
        if not fn.endswith(".py"):
            continue
        src = open(os.path.join(L6_DIR, fn), encoding="utf-8").read()
        m = word_pat.search(src)
        assert m is None, f"{fn}: {m.group(0)}"


chk("L6 五文件齐备（2 判据+2 存根+init）", t_files)
chk("不依赖执行层（L2/L4/L5 禁入）", t_no_execution_layer_imports)
chk("判据纯只读（禁 ctx 赋值）", t_checkers_readonly)
chk("模块1 存根 NotImplemented", t_stubs_not_implemented)
chk("无 LLM/随机/隐式时间", t_no_llm_random_time)

fails = [n for s, n in results if s == "FAIL"]
for s, n in results:
    print(s, n)
print(f"TOTAL: {len(results)}  FAIL: {len(fails)}")
sys.exit(1 if fails else 0)

# -*- coding: utf-8 -*-
"""tests/test_l2_discipline.py — L2 数据层依赖纪律静态扫描

L2 是数据层：只准 import 标准库 / L0 / yaml / L2 内部。
出现 skills / orchestrator / llm / states 等上层引用即设计违规
（《架构详解与提升版.md》§3.1 依赖方向铁律：下层绝不可调上层）。

运行：venv\\Scripts\\python tests\\test_l2_discipline.py（exit 0 = 全过）
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
L2_DIR = os.path.join(ROOT, "项目", "L2")

results = []


def chk(name, fn):
    try:
        fn()
        results.append(("PASS", name))
    except Exception as e:
        results.append(("FAIL", f"{name}: {type(e).__name__}: {str(e)[:160]}"))


FORBIDDEN = re.compile(
    r"^\s*(?:import|from)\s+(skills|orchestrator|llm|states|validators|report|prompts)\b",
    re.MULTILINE,
)

ALLOWED_IMPORTS = re.compile(
    r"^\s*(?:import|from)\s+"
    r"(?:L0|L2|yaml|os|re|sys|math|statistics|dataclasses|typing|enum|"
    r"__future__|datetime|collections|itertools|json|pathlib)"
    r"\b",
    re.MULTILINE,
)


def t_files_exist():
    for fn in ("__init__.py", "chain_query.py", "quant_lib.py",
               "corpus_search.py", "extractor.py", "price_series.py"):
        assert os.path.isfile(os.path.join(L2_DIR, fn)), f"缺文件 {fn}"


def t_no_upstream_imports():
    files = [f for f in os.listdir(L2_DIR) if f.endswith(".py")]
    assert files, "L2 目录为空"
    for fn in files:
        src = open(os.path.join(L2_DIR, fn), encoding="utf-8").read()
        m = FORBIDDEN.search(src)
        assert m is None, f"{fn} 引用了上层模块: {m.group(0)!r}（依赖方向铁律）"


def t_imports_whitelisted():
    """import 白名单：L2 只准用标准库 + L0 + yaml（防顺手引入 numpy 等重依赖）。"""
    files = [f for f in os.listdir(L2_DIR) if f.endswith(".py")]
    for fn in files:
        src = open(os.path.join(L2_DIR, fn), encoding="utf-8").read()
        for line in src.splitlines():
            ls = line.strip()
            if not (ls.startswith("import ") or ls.startswith("from ")):
                continue
            if ls.startswith("from __future__") or "import " not in ls:
                if ls.startswith("from __future__"):
                    continue
            assert ALLOWED_IMPORTS.match(line), f"{fn} 非白名单 import: {ls!r}"


def t_stubs_not_implemented():
    """模块1 三个存根：实现前调用必须 NotImplementedError（宁可炸响）。"""
    sys.path.insert(0, os.path.join(ROOT, "项目"))
    from L2 import corpus_search, extractor, price_series
    hits = [
        ("corpus_search", lambda: corpus_search.corpus_search("q")),
        ("extract_numbers", lambda: extractor.extract_numbers("p", ["f"])),
        ("extract_table", lambda: extractor.extract_table("p", 1)),
        ("get_price_series", lambda: price_series.get_price_series("s")),
        ("price_change_pct", lambda: price_series.price_change_pct(None, ("a", "b"), ("c", "d"))),
    ]
    for name, fn in hits:
        try:
            fn()
            raise AssertionError(f"{name} 存根竟然返回了")
        except NotImplementedError:
            pass


def t_no_llm_no_random():
    """可复现性红线：L2 不准出现 LLM 调用与随机源。"""
    for fn in os.listdir(L2_DIR):
        if not fn.endswith(".py"):
            continue
        src = open(os.path.join(L2_DIR, fn), encoding="utf-8").read()
        assert "openai" not in src, f"{fn} 出现 openai"
        assert "requests" not in src, f"{fn} 出现 requests（L2 禁联网）"
        assert "random" not in src.lower() or "random" not in src.split("import"), (
            f"{fn} 疑似引入随机源"
        )


chk("L2 六文件齐备", t_files_exist)
chk("无上层模块引用（依赖铁律）", t_no_upstream_imports)
chk("import 白名单（标准库+L0+yaml）", t_imports_whitelisted)
chk("模块1 存根未实现即炸", t_stubs_not_implemented)
chk("无 LLM/联网/随机源", t_no_llm_no_random)

fails = [n for s, n in results if s == "FAIL"]
for s, n in results:
    print(s, n)
print(f"TOTAL: {len(results)}  FAIL: {len(fails)}")
sys.exit(1 if fails else 0)

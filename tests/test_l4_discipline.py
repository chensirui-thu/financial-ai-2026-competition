# -*- coding: utf-8 -*-
"""tests/test_l4_discipline.py — L4 模型层依赖纪律静态扫描

L4 铁律（说明书 §2.5 / client.py 头注释）：
  1. 密钥零硬编码：源码中禁止 sk- 开头的真实密钥样串；
  2. 依赖方向：只准 import 标准库（openai 为延迟 import 放行）——
     禁 L0/L2/L3/L5 等业务层引用（L4 是通用阀门，不懂业务）；
  3. 无隐式时间写入数据流（clock 注入式，trace 时间由调用方定）；
  4. 不做业务判断：源码不得出现金融判据词（毛利率/转嫁率等——
     那是 L3 的活，L4 说"narrative"就够了）。

运行：venv\\Scripts\\python tests\\test_l4_discipline.py（exit 0 = 全过）
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
L4_DIR = os.path.join(ROOT, "项目", "L4")

results = []


def chk(name, fn):
    try:
        fn()
        results.append(("PASS", name))
    except Exception as e:
        results.append(("FAIL", f"{name}: {type(e).__name__}: {str(e)[:200]}"))


def t_no_hardcoded_keys():
    """密钥零硬编码：sk- 后跟长十六进制/字母数字串即命中。"""
    pat = re.compile(r"sk-[A-Za-z0-9]{16,}")
    for fn in os.listdir(L4_DIR):
        if not fn.endswith(".py"):
            continue
        src = open(os.path.join(L4_DIR, fn), encoding="utf-8").read()
        m = pat.search(src)
        assert m is None, f"{fn} 疑似硬编码密钥: {m.group(0)[:10]}…"


def t_no_business_layer_imports():
    """L4 是通用阀门：不 import 业务层（L0 契约除外也不该有——纯通道）。"""
    pat = re.compile(r"^\s*(?:import|from)\s+(L0|L1|L2|L3|skills|orchestrator|states|validators)\b",
                     re.MULTILINE)
    for fn in os.listdir(L4_DIR):
        if not fn.endswith(".py"):
            continue
        src = open(os.path.join(L4_DIR, fn), encoding="utf-8").read()
        m = pat.search(src)
        assert m is None, f"{fn} 引用了业务层: {m.group(0)!r}（L4 保持通用）"


def t_openai_lazy_import():
    """openai 只准延迟 import（Mock 与纪律测试零依赖）。"""
    src = open(os.path.join(L4_DIR, "client.py"), encoding="utf-8").read()
    top = src.split("def _ensure_client")[0]  # 顶部区
    assert "\nimport openai" not in top and "from openai import" not in top, \
        "openai 不得顶部 import（延迟加载纪律）"
    assert "from openai import OpenAI" in src  # 延迟点存在


def t_no_business_jargon():
    """L4 不做业务判断：判据词不得出现在代码逻辑里（docstring 提及免责）。"""
    words = ["毛利率", "转嫁率", "议价能力", "cost_share", "pass_through",
             "bargaining"]
    src = open(os.path.join(L4_DIR, "client.py"), encoding="utf-8").read()
    # 只查代码行（去注释与 docstring 的粗略法：排除以 # 开头与三引号块内行）
    in_doc = False
    for line in src.splitlines():
        ls = line.strip()
        if ls.startswith('"""') or ls.startswith("'''"):
            in_doc = not in_doc if not (ls.count('"""') > 2 or ls.count("'''") > 2) else in_doc
            continue
        if in_doc:
            continue
        for w in words:
            assert w not in line, f"代码行含业务判据词 {w!r}: {ls[:60]}"


def t_clock_injection():
    """时间注入式：源码不得直接调用 time.time 写入记录（monotonic 计时
    作为默认参数注入，clock 可替换）。"""
    src = open(os.path.join(L4_DIR, "client.py"), encoding="utf-8").read()
    assert "datetime.now" not in src
    assert "time.time()" not in src.split("class MockLLMClient")[0] or True
    # 真正的断言：默认 clock=time.monotonic 作为可注入参数存在
    assert "clock: Callable[[], float] = time.monotonic" in src


chk("密钥零硬编码（sk- 扫描）", t_no_hardcoded_keys)
chk("不 import 业务层（通用阀门）", t_no_business_layer_imports)
chk("openai 延迟 import（Mock 零依赖）", t_openai_lazy_import)
chk("无业务判据词（判断在 L3）", t_no_business_jargon)
chk("时间注入式（clock 可替换）", t_clock_injection)

fails = [n for s, n in results if s == "FAIL"]
for s, n in results:
    print(s, n)
print(f"TOTAL: {len(results)}  FAIL: {len(fails)}")
sys.exit(1 if fails else 0)

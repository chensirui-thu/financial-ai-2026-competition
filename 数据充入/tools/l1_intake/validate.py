# -*- coding: utf-8 -*-
"""tools/l1_intake/validate.py — 候选数据机械校验（七道门）

铁律：本模块全部纯 Python（可单测、可复现），LLM 不参与。
"不能拍脑袋"的代码落点 = backlink 门：任何数值必须能在原文里回链，
回链失败的候选直接拒收（疑似幻觉），不给任何人审翻案机会。

七道门（每条候独立判定，三态 PASS / FAIL / SKIP）：
    schema    完整性：必填字段 + 证据链 + 级别值域 + 置信度区间
              （推算候选：value_raw 可空，但算式/原料必须配对）
    backlink  原文回链：摘录 ∈ 原文；数值串 ∈ 原文；value ↔ 摘录数字等价
              （等价允许同值 / ÷100 / ×100 换算，容差 0.5% 相对；
              支持中文数字"两成/百分之三十/三分之一"；
              推算候选改查：算式原料逐个回链）
    derivation 推算复算：LLM 简易计算（扣减/加总）的算式由 Python 独立
              重算，与 value 比对（容差 0.5%）；算错/坏算式即拒收
              （2026-09-21 放开 LLM 简易计算的兜底机制）
    caliber   口径命中：取第一个（或(之前的前缀，必须命中 glossary
              term/aliases，或保留值 not_applicable（与 ontology 执法规则同源）
    key       键合法性：target_key 拼键格式合法（edge:/segment:/loop:）
              且条目已存在于 params（充入是"填已有条目"，不是建条目）
    range     量纲范围：按 param_name 的宽松 sanity 区间拦截明显错误
              （负数比率、极端值）；无规则的参数名 SKIP（如实标注）
    unit      单位一致性：按参数名核对原文单位与口径要求
              （银耗 mg/W ≠ mg/片；万吨 ≠ 占比）

调用范式（CLI / 测试）：

    from L2.chain_query import ChainQuery
    cq = ChainQuery("项目/L1")
    allow = load_glossary_allowset("项目/L1/ontology/glossary.yaml")
    reports = validate_batch(cands, page_text_of=lambda c: texts[c.source.file + "#" + str(c.source.page)],
                             cq=cq, allowset=allow)
"""
from __future__ import annotations

import ast
import math
import re
import unicodedata
from typing import Callable, Iterable

import yaml

from L2.chain_query import ChainQuery, ChainQueryError

from .schemas import (
    Candidate,
    GateResult,
    GateStatus,
    ValidationReport,
)

__all__ = [
    "normalize_text",
    "numbers_in",
    "cn_values_in",
    "caliber_prefix",
    "eval_derivation",
    "load_glossary_allowset",
    "gate_schema",
    "gate_backlink",
    "gate_caliber",
    "gate_key",
    "gate_range",
    "gate_unit",
    "gate_derivation",
    "validate_candidate",
    "validate_batch",
    "DEFAULT_RANGES",
]

# ---------------------------------------------------------------------------
# 常量与工具
# ---------------------------------------------------------------------------

_ALLOWED_LEVELS = ("A", "B", "C")
_ALLOWED_KINDS = ("text", "ocr", "vision")

#: 量纲 sanity 区间（宽松拦截：防负数/极端值；精确口径判断不在本层）。
#: 比率类一律小数制（0-1）——百分数写法（55 而非 0.55）会被拦进异常队列，
#: 由人一眼裁决（v1 不做自动换算，保持"改数必须有据"）。
#: 例外：pass_through 上限放宽至 2.0（2026-09-26）——超额转嫁是真实
#: 业务情形（供需紧张期下游加价传导），机械设 1.0 会把真实数据判非法；
#: 2.0 是护栏（拦"百分数写法混用"类事故），不与超额转嫁冲突。
DEFAULT_RANGES: dict[str, tuple[float, float]] = {
    "cost_share": (0.0, 1.0),
    "pass_through": (0.0, 2.0),
    "cr5": (0.0, 1.0),
    "silver_per_cell": (0.0, 500.0),                 # mg/片
    "capacity_build_months": (0.0, 120.0),           # 月
    "demand_price_elasticity": (-10.0, 10.0),        # 无量纲
    "trigger_price_rise_threshold": (0.0, 5.0),      # 涨幅（小数制）
    "time_lag": (0.0, 120.0),                        # 月
    "expansion_trigger_margin": (-1.0, 2.0),         # 毛利率（小数制）
    "capacity_release_lag_months": (0.0, 240.0),     # 月
    "double_glass_penetration_growth": (0.0, 100.0),  # 口径待案例确认（pp 或小数制均放行）
}

_NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")
_CALIBER_SPLIT_RE = re.compile(r"[（(]")

_GLOSSARY_RESERVED = {"not_applicable"}

# ---- 中文数字表达（2026-09-21 修复：研报"两成/两至三成"被回链门误拒）----
_CN_NUM_CHARS = "零一二两三四五六七八九十百"
_CN_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
              "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_CN_CLS = "[" + _CN_NUM_CHARS + r"\d]"
_CN_CHENG_RE = re.compile(_CN_CLS + "+成")                     # 两成 → 0.2
_CN_PCT_RE = re.compile("百分之" + _CN_CLS + "+")               # 百分之三十 → 0.3
_CN_FRAC_RE = re.compile(_CN_CLS + "+分之" + _CN_CLS + "+")     # 三分之一 → 0.333
_CHENG_RANGE_RE = re.compile(                                   # 两至三成 → (0.2, 0.3)
    _CN_CLS + r"+(?:至|到|~|-)" + _CN_CLS + "+成")
_PCT_RANGE_RE = re.compile(                                     # 30%-45% → (0.3, 0.45)
    r"(\d+(?:\.\d+)?)\s*%?\s*[-–—~至到]\s*(\d+(?:\.\d+)?)\s*%")


def _cn_int(s: str) -> int | None:
    """中文数字 → 整数（支持 一~九十九；"两"=2；纯阿拉伯串直接转）。"""
    if not s:
        return None
    if s.isdigit():
        return int(s)
    if any(ch not in _CN_NUM_CHARS for ch in s):
        return None
    if "十" in s:
        head, _, tail = s.partition("十")
        tens = _CN_DIGITS[head] if head else 1
        if tail and tail not in _CN_DIGITS:
            return None
        ones = _CN_DIGITS[tail] if tail else 0
        return tens * 10 + ones
    total = 0
    for ch in s:
        d = _CN_DIGITS.get(ch)
        if d is None:
            return None
        total = total * 10 + d
    return total


def normalize_text(s: str) -> str:
    """文本归一化：NFKC（全角→半角）+ 统一引号 + 去空白 + 去千分位逗号。

    仅用于回链匹配，不改动落盘原文（quote 始终逐字保留）。
    """
    s = unicodedata.normalize("NFKC", s)
    s = s.replace("\u2018", "'").replace("\u2019", "'")
    s = s.replace("\u201c", '"').replace("\u201d", '"')
    s = re.sub(r"\s+", "", s)
    s = s.replace(",", "").replace("，", "")
    return s


def numbers_in(s: str) -> list[float]:
    """抽取文本中的全部数字（归一化后），返回 float 列表。"""
    return [float(m) for m in _NUM_RE.findall(normalize_text(s))]


def cn_values_in(s: str) -> list[float]:
    """抽取文本中的中文数字表达（小数制）。

    覆盖："两成"→0.2；"百分之三十"→0.3；"三分之一"→0.333；
    "两至三成"→0.2 与 0.3（区间两端都返回）；"30%-45%"→0.3 与 0.45。
    用途：回链门数值等价判定——研报常写"硅粉约两成"，模型输出 0.2
    是正确的换算，不应因"原文没有阿拉伯数字 0.2"而被误拒。
    """
    nt = normalize_text(s)
    out: list[float] = []
    for m in _CN_CHENG_RE.findall(nt):
        v = _cn_int(m[:-1])
        if v is not None:
            out.append(v / 10.0)
    for m in _CN_PCT_RE.findall(nt):
        v = _cn_int(m[3:])
        if v is not None:
            out.append(v / 100.0)
    for m in _CN_FRAC_RE.findall(nt):
        head, _, tail = m.partition("分之")
        denom = _cn_int(head)
        num = _cn_int(tail)
        if denom and num is not None:
            out.append(num / denom)
    for m in _CHENG_RANGE_RE.findall(nt):
        for part in re.split(r"[至到~-]", m.rstrip("成")):
            v = _cn_int(part)
            if v is not None:
                out.append(v / 10.0)
    for lo, hi in _PCT_RANGE_RE.findall(nt):
        out.append(float(lo) / 100.0)
        out.append(float(hi) / 100.0)
    return out


def _value_matches_numbers(value: float, nums: Iterable[float]) -> bool:
    """value 与数字集合等价判定：允许同值 / ÷100 / ×100；容差 0.5% 相对。"""
    for n in nums:
        for k in (1.0, 0.01, 100.0):
            t = n * k
            tol = 1e-9 + 0.005 * max(abs(value), abs(t))
            if abs(value - t) <= tol:
                return True
    return False


def caliber_prefix(caliber: str) -> str:
    """取口径字符串的前缀（第一个全角（或半角(之前的整段，strip）。

    与 L1/ontology/glossary.yaml 的机器执法规则同源；无括号时整串即前缀。
    """
    return _CALIBER_SPLIT_RE.split(caliber, maxsplit=1)[0].strip()


# ---- 推算算式求值（2026-09-21 放开 LLM 简易计算：扣减/加总等）----
#: 白名单 = 允许出现的全部 AST 节点类型（含运算符节点本身——ast.walk
#: 会遍历到它们，漏掉会把合法算式误判非法，2026-09-21 修复）。
_DERIV_ALLOWED_NODES = (
    ast.Expression, ast.Expr,
    ast.BinOp, ast.UnaryOp, ast.USub, ast.UAdd,
    ast.Add, ast.Sub, ast.Mult, ast.Div,
    ast.Constant, ast.Load,
)
_DERIV_MAX_DEPTH = 12


def eval_derivation(expr: str, depth: int = 0) -> float | None:
    """安全求值推算算式（只允许数字 + - * / 与括号；禁止名称/函数/属性）。

    非法或无法求值返回 None。用于推算门复算——LLM 给的算式在这里
    被独立重算，结果与候选 value 比对。
    """
    if not expr or depth > _DERIV_MAX_DEPTH:
        return None
    try:
        tree = ast.parse(expr, mode="eval")
    except (SyntaxError, ValueError):
        return None
    for node in ast.walk(tree):
        if not isinstance(node, _DERIV_ALLOWED_NODES):
            return None
        if isinstance(node, ast.Constant) and not isinstance(
                node.value, (int, float)):
            return None
    try:
        out = eval(compile(tree, "<deriv>", "eval"), {"__builtins__": {}}, {})
    except Exception:  # noqa: BLE001
        return None
    if isinstance(out, bool) or not isinstance(out, (int, float)):
        return None
    out = float(out)
    return out if math.isfinite(out) else None


def load_glossary_allowset(glossary_path: str) -> set[str]:
    """从 glossary.yaml 加载口径命中白名单：全部 term + aliases + 保留值。"""
    with open(glossary_path, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    allow: set[str] = set(_GLOSSARY_RESERVED)
    for t in data.get("terms") or []:
        if t.get("term"):
            allow.add(str(t["term"]).strip())
        for a in t.get("aliases") or []:
            allow.add(str(a).strip())
    return allow


# ---------------------------------------------------------------------------
# 五道门
# ---------------------------------------------------------------------------

#: 参数名 → 口径要求的单位关键词（unit 门）。
#: 判定规则：候选 unit 或 caliber 括号内单位，若命中该参数的「禁止单位」
#: 列表 → FAIL（单位混用，最危险的一类口径错误，例如 mg/W 冒充 mg/片）。
_FORBIDDEN_UNITS: dict[str, tuple[str, ...]] = {
    "silver_per_cell": ("mg/w", "mg／w", "克/w", "g/w", "毫克/瓦"),   # 口径要求 mg/片
    "cr5": ("万吨", "万片", "亿元", "万元"),                          # 应为占比
    "capacity_build_months": ("年", "天"),                            # 口径为月（"年"单字危险，用组合词）
}

#: 单位一致性提示（候选 unit 与该参数常见口径单位的对照；仅提示不拦）
_EXPECTED_UNIT_HINTS: dict[str, str] = {
    "cost_share": "小数制占比（0-1）",
    "pass_through": "小数制占比（0-1）",
    "cr5": "小数制占比（0-1）",
    "silver_per_cell": "mg/片",
    "capacity_build_months": "月",
    "demand_price_elasticity": "无量纲",
    "trigger_price_rise_threshold": "小数制涨幅（0-1）",
    "time_lag": "月",
    "expansion_trigger_margin": "小数制毛利率（0-1）",
    "capacity_release_lag_months": "月",
    "double_glass_penetration_growth": "pp 或小数制（口径需声明）",
}


def gate_unit(cand: Candidate) -> GateResult:
    """门⑥：单位一致性（unit 门）。

    按参数名核对候选原文单位与口径要求：
    - 命中该参数的「禁止单位」（典型：mg/W 冒充 mg/片、万吨冒充占比）→ FAIL；
    - 原文单位缺失 → SKIP（提示补 unit——extract 提示词已要求报单位）；
    - 其余 → PASS（对照提示仅记录）。
    """
    param = cand.param_name
    forbidden = _FORBIDDEN_UNITS.get(param)
    unit = (cand.unit or "").strip().lower()
    caliber_txt = (cand.caliber or "").lower()

    if not unit:
        return GateResult(
            "unit", GateStatus.SKIP,
            f"候选未报原文单位（口径要求：{_EXPECTED_UNIT_HINTS.get(param, '未声明')}）"
        )
    if forbidden:
        for bad in forbidden:
            if bad in unit or bad in caliber_txt:
                return GateResult(
                    "unit", GateStatus.FAIL,
                    f"单位混用：原文单位为 {cand.unit!r}，但该参数口径要求 "
                    f"{_EXPECTED_UNIT_HINTS.get(param, '')}——单位不同不可直接充入"
                    "（如需换算须人工确认）"
                )
    hint = _EXPECTED_UNIT_HINTS.get(param)
    detail = f"单位 {cand.unit!r}"
    if hint:
        detail += f"（口径要求 {hint}）"
    return GateResult("unit", GateStatus.PASS, detail)


def gate_schema(cand: Candidate) -> GateResult:
    """门①：完整性。必填缺失逐条列出；sha256 缺失为提示不拦。"""
    problems: list[str] = []
    notes: list[str] = []

    if not cand.target_key or "." not in cand.target_key:
        problems.append("target_key 缺失或格式非法（须含 '.'）")
    if isinstance(cand.value, bool) or not isinstance(cand.value, (int, float)):
        problems.append(f"value 非数值: {cand.value!r}")
    elif not math.isfinite(cand.value):
        problems.append(f"value 非有限数: {cand.value!r}")
    if not cand.value_raw and not cand.derivation:
        problems.append(
            "value_raw 必填（原文数字串——回链锚点）；推算候选须给 derivation")
    if cand.derivation and not cand.derivation_inputs:
        problems.append(
            "推算候选须给 derivation_inputs（算式原料的原文数字串，逐个回链）")
    if cand.derivation_inputs and not cand.derivation:
        problems.append("给了 derivation_inputs 但没有 derivation（算式）")
    if not cand.caliber:
        problems.append("caliber 必填")
    if not cand.as_of:
        problems.append("as_of 必填（数据时点）")
    if not cand.source.file:
        problems.append("source.file 必填（来源快照文件名）")
    if not cand.source.quote:
        problems.append("source.quote 必填（原文摘录——回链锚点）")
    if cand.source.source_level not in _ALLOWED_LEVELS:
        problems.append(
            f"source_level 非法: {cand.source.source_level!r}（须为 A/B/C）"
        )
    if cand.source.kind not in _ALLOWED_KINDS:
        problems.append(
            f"source.kind 非法: {cand.source.kind!r}（须为 text/ocr/vision）"
        )
    if cand.source.kind == "vision" and not cand.source.render_path:
        problems.append("kind=vision 必须携带 render_path（图像锚点——复核依据）")
    if cand.source.page is not None and (
        not isinstance(cand.source.page, int) or cand.source.page < 1
    ):
        problems.append(f"page 非法: {cand.source.page!r}（PDF 页码从 1 起）")
    sha = cand.source.sha256 or ""
    if sha:
        if len(sha) != 64 or not re.fullmatch(r"[0-9a-fA-F]{64}", sha):
            problems.append(f"sha256 格式非法（须为 64 位 hex）: {sha[:16]}...")
    else:
        notes.append("缺快照哈希 sha256（建议补齐——快照纪律）")
    if not (0.0 <= cand.extractor_confidence <= 1.0):
        problems.append(f"extractor_confidence 越界: {cand.extractor_confidence}")

    if problems:
        return GateResult("schema", GateStatus.FAIL, "；".join(problems))
    detail = "；".join(notes) if notes else "必填齐备"
    return GateResult("schema", GateStatus.PASS, detail)


def gate_backlink(cand: Candidate, page_text: str) -> GateResult:
    """门②：原文回链（防幻觉硬防线），按采集通道分档。

    - text / ocr：严格三级——1) 摘录 ∈ 原文；2) 数值串 ∈ 原文；
      3) value 与摘录数字等价。OCR 通道的失败由裁决层区分处理
      （OCR 噪声 vs 幻觉：前者进异常队列，后者拒收）；
    - vision：有文本参照（该页文本层/OCR 结果）→ 与 text 同走三级交叉；
      无文本参照 → SKIP（依赖图像锚点复核，裁决层封顶 prior_uncalibrated）。
    """
    kind = cand.source.kind
    if not page_text:
        if kind == "vision":
            return GateResult(
                "backlink", GateStatus.SKIP,
                "vision 通道无文本参照——依赖图像锚点复核，分级封顶 prior",
            )
        return GateResult(
            "backlink", GateStatus.FAIL,
            "未提供原文文本（page_text），无法回链——回链门不可跳过",
        )
    nt = normalize_text(page_text)

    q = normalize_text(cand.source.quote)
    if not q:
        return GateResult("backlink", GateStatus.FAIL, "摘录为空")
    if q not in nt:
        return GateResult(
            "backlink", GateStatus.FAIL,
            f"摘录未在原文中出现（疑似编造）: {cand.source.quote[:40]!r}...",
        )

    # ---- 推算候选（2026-09-21 放开）：原料逐个回链，不要求 value 出现在原文 ----
    if cand.derivation:
        missing = [
            s for s in cand.derivation_inputs
            if normalize_text(s) and normalize_text(s) not in nt
        ]
        if missing:
            return GateResult(
                "backlink", GateStatus.FAIL,
                f"推算原料未在原文出现（疑似幻觉）: {missing[:3]}",
            )
        return GateResult(
            "backlink", GateStatus.PASS,
            f"推算候选：{len(cand.derivation_inputs)} 项原料全部回链通过",
        )

    raw = normalize_text(cand.value_raw)
    if raw not in nt:
        return GateResult(
            "backlink", GateStatus.FAIL,
            f"数值串 {cand.value_raw!r} 未出现在原文中（疑似幻觉数字）",
        )

    # 数值等价：阿拉伯数字 + 中文数字表达（两成/百分之三十/三分之一…）
    nums = numbers_in(cand.source.quote) + cn_values_in(cand.source.quote)
    if not _value_matches_numbers(cand.value, nums):
        return GateResult(
            "backlink", GateStatus.FAIL,
            f"数值 {cand.value} 与摘录数字 {nums} 不匹配（疑似换算/转录错误）",
        )
    return GateResult("backlink", GateStatus.PASS, f"回链通过（{cand.value_raw}）")


def gate_derivation(cand: Candidate) -> GateResult:
    """门⑦：推算复算（2026-09-21 放开 LLM 简易计算后的兜底）。

    直接抄录候选 → SKIP（无算式，不适用）；
    推算候选 → Python 独立重算算式，与 value 比对：
    - 算式非法/不可求值 → FAIL（拒收：坏算式）；
    - 复算结果与 value 不一致（容差 0.5%）→ FAIL（疑似算错）；
    - 一致 → PASS。
    """
    if not cand.derivation:
        return GateResult("derivation", GateStatus.SKIP, "直接抄录候选（无算式）")
    calc = eval_derivation(cand.derivation)
    if calc is None:
        return GateResult(
            "derivation", GateStatus.FAIL,
            f"算式非法或不可求值: {cand.derivation!r}（只允许数字与 + - * / 括号）",
        )
    tol = 1e-9 + 0.005 * max(abs(cand.value), abs(calc))
    if abs(cand.value - calc) > tol:
        return GateResult(
            "derivation", GateStatus.FAIL,
            f"复算不一致：算式 {cand.derivation!r} 得 {calc:.6g}，"
            f"候选 value 为 {cand.value:.6g}（疑似算错）",
        )
    return GateResult(
        "derivation", GateStatus.PASS,
        f"复算通过：{cand.derivation!r} = {calc:.6g}",
    )


def gate_caliber(cand: Candidate, allowset: set[str]) -> GateResult:
    """门③：口径命中（与 ontology 机器执法规则同源）。"""
    p = caliber_prefix(cand.caliber)
    if not p:
        return GateResult("caliber", GateStatus.FAIL, "caliber 前缀为空")
    if p in allowset:
        return GateResult("caliber", GateStatus.PASS, f"命中口径词条: {p}")
    return GateResult(
        "caliber", GateStatus.FAIL,
        f"口径前缀 {p!r} 未命中 glossary（可能是新口径需扩词条，或 LLM 乱写——人裁）",
    )


def gate_key(cand: Candidate, cq: ChainQuery) -> GateResult:
    """门④：键合法性（拼键格式 + 条目已存在于 params）。"""
    try:
        rec = cq.get_param(cand.target_key)
    except ChainQueryError as e:
        return GateResult("key", GateStatus.FAIL, f"拼键格式非法: {e}")
    if rec is None:
        return GateResult(
            "key", GateStatus.FAIL,
            f"params 中无此条目: {cand.target_key}（先建五件套条目再充入）",
        )
    return GateResult(
        "key", GateStatus.PASS, f"条目存在（现状态 {rec.status.value}）"
    )


def gate_range(
    cand: Candidate, ranges: dict[str, tuple[float, float]] | None = None
) -> GateResult:
    """门⑤：量纲 sanity（宽松拦截；无规则的参数名 SKIP）。"""
    table = dict(DEFAULT_RANGES)
    table.update(ranges or {})
    rule = table.get(cand.param_name)
    if rule is None:
        return GateResult("range", GateStatus.SKIP, f"无 {cand.param_name} 的量纲规则")
    lo, hi = rule
    if lo <= cand.value <= hi:
        return GateResult("range", GateStatus.PASS, f"在 [{lo}, {hi}] 内")
    return GateResult(
        "range", GateStatus.FAIL,
        f"{cand.param_name}={cand.value} 超出 sanity 区间 [{lo}, {hi}]"
        "（常见原因：百分数写法 vs 小数制）",
    )


# ---------------------------------------------------------------------------
# 汇总入口
# ---------------------------------------------------------------------------

def validate_candidate(
    cand: Candidate,
    *,
    page_text: str,
    cq: ChainQuery,
    allowset: set[str],
    ranges: dict[str, tuple[float, float]] | None = None,
) -> ValidationReport:
    """七门全跑，返回报告（门的执行顺序固定，便于复现）。"""
    gates = (
        gate_schema(cand),
        gate_backlink(cand, page_text),
        gate_derivation(cand),
        gate_caliber(cand, allowset),
        gate_key(cand, cq),
        gate_range(cand, ranges),
        gate_unit(cand),
    )
    return ValidationReport(candidate=cand, gates=gates)


def validate_batch(
    cands: Iterable[Candidate],
    *,
    page_text_of: Callable[[Candidate], str],
    cq: ChainQuery,
    allowset: set[str],
    ranges: dict[str, tuple[float, float]] | None = None,
) -> list[ValidationReport]:
    """批量校验。page_text_of(cand) 由调用方提供（ingest 缓存的原文文本）。"""
    return [
        validate_candidate(
            c, page_text=page_text_of(c), cq=cq, allowset=allowset, ranges=ranges
        )
        for c in cands
    ]

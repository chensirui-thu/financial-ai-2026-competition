"""L3/pass_through.py — 成本转嫁敏感性判据

《架构详解与提升版.md》§2.1 核心公式：

    Δ毛利率 = -cost_share × Δ价格 × (1 - pass_through)

纪律：
- pass_through 严禁默认取 1.0（默认完全转嫁是最常见的分析错误）——
  本 Skill 结构上要求传入 bargaining_power 给出的区间或 params 校准值，
  不设默认值；
- 全区间运算（L2 quant_lib 区间算术）：三个输入中任何一个是区间，
  结果就是区间；符号约定乙（幅度带符号）下负缩放自动翻转端点；
- cost_share 与 Δ价格必须同口径（营业成本口径 × 同口径价格变动），
  口径比对在 cost_structure Skill，本层只校验值域。

依赖：L0 / L2.quant_lib / L3._base / 标准库。无 LLM、无 I/O。
"""

from __future__ import annotations

from typing import Sequence

from L0.enums import Confidence
from L2 import quant_lib as ql
from L3._base import SkillResult, merge_evidence_ids

__all__ = ["margin_sensitivity", "BLOCKING_PASS_THROUGH_MAX"]

#: 阻断判定：转嫁率区间上界低于该值 → 该边视为传导阻断点
#: （阻断的金融含义：涨价几乎全吃在环节自身毛利里，传不下去）
BLOCKING_PASS_THROUGH_MAX = 0.30

#: 转嫁率合法值域上限（2026-09-26 放宽：原 [0,1] → [0,2]）。
#: 依据：超额转嫁是真实业务情形——供需紧张时下游环节可把上游涨价
#: 连同自身加价一并传导（典型：2021 年硅片紧缺期、限产期的价格弹性
#: 放大），机械设 100% 上限会把真实数据判为非法。
#: 仍保留上限：≤2.0 是护栏而非业务判断——它拦住的是"百分数写法混用"
#: （填 115 意图 1.15）一类事故，不与真实的超额转嫁冲突。
#: 超过 1.0 的参数会带 over_passthrough 标记（报告可见，如实披露）。
PASS_THROUGH_MAX = 2.0


def margin_sensitivity(
    cost_share: float | tuple[float, float],
    price_change_pct: float | tuple[float, float],
    pass_through: float | tuple[float, float],
    evidence_ids: Sequence[str] = (),
    pass_through_max: float = PASS_THROUGH_MAX,
) -> SkillResult:
    """Δ毛利率 = -cost_share × Δ价格 × (1 - pass_through)（区间版）。

    参数均可为点值或 (low, high) 区间。返回 SkillResult：
    result = {"margin_delta": (lo, hi), "is_blocking": bool,
              "retention": (lo, hi),   # 1 - pass_through（超额转嫁时为负，
                                       #  金融含义：不仅完全转嫁还额外加价，
                                       #  本环节毛利不降反升）
              "over_passthrough": bool}  # 是否超额转嫁（pt > 1）

    值域：cost_share ∈ [0,1]（成本占比上限是不变量）；
    pass_through ∈ [0, pass_through_max]（默认 2.0，见 PASS_THROUGH_MAX 注释）。
    """
    cs = ql.interval(*cost_share) if isinstance(cost_share, (tuple, list)) else ql.interval(cost_share, cost_share)
    pc = ql.interval(*price_change_pct) if isinstance(price_change_pct, (tuple, list)) else ql.interval(price_change_pct, price_change_pct)
    pt = ql.interval(*pass_through) if isinstance(pass_through, (tuple, list)) else ql.interval(pass_through, pass_through)

    # ---- 值域校验（结构性护栏，不是业务判断）----
    if not (0.0 <= cs[0] and cs[1] <= 1.0):
        raise ValueError(f"cost_share 应在 [0,1]: {cs}")
    if not (0.0 <= pt[0] and pt[1] <= pass_through_max):
        raise ValueError(
            f"pass_through 应在 [0,{pass_through_max}]（超额转嫁允许 >1，"
            f"上限为护栏——请复核是否百分数写法混用）: {pt}")

    one = ql.interval(1.0, 1.0)
    retention = ql.interval_sub(one, pt)   # 超额转嫁时 ends < 0（毛利反升）
    delta = ql.interval_scale(ql.interval_mul(cs, pc), -1.0)  # -cs×pc
    delta = ql.interval_mul(delta, retention)     # ×(1-pt)

    is_blocking = pt[1] <= BLOCKING_PASS_THROUGH_MAX
    over_passthrough = pt[0] > 1.0 or pt[1] > 1.0

    assumptions = [
        f"cost_share={list(cs)}，Δ价格={list(pc)}，转嫁率={list(pt)}",
        f"转嫁率区间上界 {pt[1]} "
        + ("≤ 0.30 → 判传导阻断点" if is_blocking else "> 0.30，未达阻断线"),
    ]
    if over_passthrough:
        assumptions.append(
            f"⚠ 超额转嫁（pass_through>1，值域上限 {pass_through_max}）："
            "本环节不仅全额转嫁还额外加价——须以供需紧张/议价强势的证据"
            "支撑，报告将如实披露该项")

    return SkillResult(
        result={
            "margin_delta": delta,          # 毛利率变动区间（pp/%）
            "retention": retention,         # 自留比例区间（>1 转嫁时为负）
            "is_blocking": is_blocking,     # 是否传导阻断点
            "over_passthrough": over_passthrough,
        },
        formula="Δ毛利率 = -cost_share × Δ价格 × (1 - pass_through)（区间算术）",
        assumptions=tuple(assumptions),
        evidence_ids=merge_evidence_ids(evidence_ids),
        confidence=Confidence.MID,  # 公式确定性；区间宽度由上游输入决定
    )

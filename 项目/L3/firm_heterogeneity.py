"""L3/firm_heterogeneity.py — 企业异质性判据（缺陷⑥：环节结论落到企业）

《架构详解与提升版.md》§3.5 firm_heterogeneity，三项调整：
1. 成本曲线分位：低成本企业在涨价中受益更多、跌价中活得更久；
2. 垂直一体化对冲（★关键）：内部传导≠市场传导——
   net_impact = Σ(各环节影响 × 营收占比) − 内部交易抵消；
3. 财务耐力打分（读 config financial_endurance section）：
   货币资金/有息负债 × w1 + 杠杆健康 × w2 + 经营现金流/有息负债 × w3
   → 0-1 分 → strong/mid/weak 三档（"受损企业谁先扛不住"排序用）。

财务耐力三指标归一化（0-1，越高越耐久）：
    cash_to_debt      = 货币资金 / 有息负债        （≥1 → 1 分）
    leverage          = 1 − 资产负债率/预警线        （负债率≥预警线 → 0 分）
    ocf_to_debt       = 经营现金流 / 有息负债        （≥0.5 → 1 分）

依赖：L0 / L3._base / 标准库。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from L0.enums import Confidence, ImpactSign, Intensity
from L3._base import SkillResult, ConfigError, merge_evidence_ids

__all__ = ["financial_endurance", "adjust_for_firm", "FirmProfile", "SegmentExposure"]


def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def financial_endurance(
    cash_to_debt: float | None,
    asset_liability_ratio: float | None,
    ocf_to_debt: float | None,
    thresholds: dict,
    mvp_two_indicator: bool = False,
) -> SkillResult:
    """财务耐力打分（§10-2：完整三指标；MVP 可裁剪两指标）。

    缺指标：跳过并在 insufficient 声明（可用指标权重自动归一）；
    全缺：拒绝打分（ConfigError）。
    """
    fe = thresholds.get("financial_endurance") or {}
    weights_cfg = fe.get("weights") or {}
    alerts = {
        "cash": float(fe.get("cash_to_debt_alert", {}).get("value", 0.5)),
        "alr": float(fe.get("asset_liability_ratio_alert", {}).get("value", 0.70)),
    }
    grade = fe.get("grade_lines") or {}

    inputs = {
        "cash_to_debt": cash_to_debt,
        "asset_liability_ratio": asset_liability_ratio,
        "operating_cashflow_to_debt": ocf_to_debt,
    }
    if mvp_two_indicator:
        inputs.pop("operating_cashflow_to_debt")

    scores: dict[str, float] = {}
    used_w: dict[str, float] = {}
    missing: list[str] = []
    for k, v in inputs.items():
        if v is None:
            missing.append(k)
            continue
        if k == "cash_to_debt":
            scores[k] = _clamp01(v)                      # ≥1 → 1
        elif k == "asset_liability_ratio":
            scores[k] = _clamp01(1.0 - v / alerts["alr"])  # ≥预警线 → 0
        else:
            scores[k] = _clamp01(v / 0.5)                # ≥0.5 → 1
        used_w[k] = float(weights_cfg.get(k, 0.0))

    if not scores:
        raise ConfigError("财务耐力三指标全缺：无输入不打分")
    w_sum = sum(used_w.values())
    if w_sum <= 0:
        raise ConfigError(f"权重配置为 0: {used_w}")
    total = sum(scores[k] * used_w[k] for k in scores) / w_sum

    strong_line = float(grade.get("strong", 0.6))
    mid_line = float(grade.get("mid", 0.35))
    if total >= strong_line:
        grade_band = "strong"
    elif total >= mid_line:
        grade_band = "mid"
    else:
        grade_band = "weak"

    return SkillResult(
        result={"score": total, "grade": grade_band,
                "component_scores": {k: round(v, 4) for k, v in scores.items()}},
        formula=(
            "耐力分 = Σ(指标归一分×权重)/Σ权重；归一锚：cash_debt≥1→1、"
            f"负债率≥{alerts['alr']}→0、ocf_debt≥0.5→1"
        ),
        assumptions=(f"使用指标 {len(scores)}/{len(inputs)}（权重自动归一）",),
        evidence_ids=(),
        confidence=Confidence.MID,
        insufficient=tuple(f"缺指标: {m}" for m in missing),
    )


@dataclass(frozen=True)
class SegmentExposure:
    """企业在某环节的暴露：营收占比 + 该环节的冲击方向。"""

    segment_id: str
    revenue_share: float            # 0-1
    impact_sign: ImpactSign         # 该环节受冲击的方向
    internal_hedge: float = 0.0     # 内部交易抵消比例（0-1，无一体化为 0）


def adjust_for_firm(
    firm_id: str,
    firm_name: str,
    exposures: Sequence[SegmentExposure],
    thresholds: dict,
    evidence_ids: Sequence[str] = (),
    tier_hint: str | None = None,
) -> SkillResult:
    """环节结论 → 企业净影响（一体化对冲后的净值）。

    net 判定规则：加总各暴露的正负贡献（share 为权重），
    正负相抵后净方向即 net_sign；|净权重| < exposure_min_share → MIXED。
    tier（梯队）：净利好→受益 / 净利空→受损 / 对冲明显→分化。
    """
    fh = thresholds.get("firm_heterogeneity") or {}
    min_share = float(fh.get("exposure_min_share", {}).get("value", 0.05))

    net = 0.0
    for e in exposures:
        if e.revenue_share < min_share:
            continue  # 重要性水平以下忽略
        if e.impact_sign == ImpactSign.POSITIVE:
            net += e.revenue_share * (1.0 - e.internal_hedge)
        elif e.impact_sign == ImpactSign.NEGATIVE:
            net -= e.revenue_share * (1.0 - e.internal_hedge)

    if net > min_share:
        net_sign, tier = ImpactSign.POSITIVE, "受益"
    elif net < -min_share:
        net_sign, tier = ImpactSign.NEGATIVE, "受损"
    else:
        net_sign, tier = ImpactSign.MIXED, "分化"

    if tier_hint:
        tier = tier_hint  # 调用方有更准梯队信息时覆盖

    return SkillResult(
        result={
            "firm_id": firm_id,
            "firm_name": firm_name,
            "net_sign": net_sign.value,
            "net_score": round(net, 4),
            "tier": tier,
            "hedge_applied": any(e.internal_hedge > 0 for e in exposures),
        },
        formula=(
            "净影响 = Σ(环节方向 × 营收占比 × (1−内部抵消))；"
            f"|净| < {min_share} 判 MIXED"
        ),
        assumptions=tuple(
            f"{e.segment_id}: share={e.revenue_share}, sign={e.impact_sign.value}, "
            f"hedge={e.internal_hedge}" for e in exposures
        ),
        evidence_ids=merge_evidence_ids(evidence_ids),
        confidence=Confidence.MID,
        insufficient=(),
    )

"""L3/bargaining_power.py — 议价能力判据（传导阻断分析的引擎）

《架构详解与提升版.md》§2.2 五判据规则化打分（每项给分并留痕，不用 LLM）：

    判据            上游强的信号        下游强的信号
    产能利用率      高位（>0.90）       低位（<0.70）
    行业集中度 CR5  高（>0.60）         低（<0.40）
    毛利率水位      正且健康（>0.10）   深度亏损（<0）
    库存周转天数    低（<30天，缺货）   高（>90天，有缓冲）
    客户集中度      分散（<0.60）       集中（被大客户压价）

输出：pass_through 建议区间（不给点估计给区间）+ 判据清单 + evidence_ids。
区间来自 config 的 pass_through_bands（先验兜底）；S5 实际使用时以 params
校准值优先，此表做 sanity check。

缺数据降级（拍板点1）：判据条数 < evidence_degrade_below(3) 时
confidence 降一档但仍出结论；判据全缺时拒绝输出（没有判断的判断不存在）。

输入约定：五判据输入由调用方（S4）从 params/Evidence 取好传入，
本 Skill 不查库——判据值从哪来（cr5 走 require_param、利用率走 corpus
时序）是状态机的取数职责，不是判据职责。

依赖：L0 / L3._base / 标准库。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from L0.enums import Confidence, Intensity
from L3._base import (
    SkillResult,
    ConfigError,
    band_by_value,
    confidence_from_status,
    load_thresholds,
    merge_evidence_ids,
)

__all__ = ["CriterionInput", "assess"]


@dataclass(frozen=True)
class CriterionInput:
    """单条判据输入：值 + 证据 + 口径说明。值 None = 该判据缺数据。"""

    name: str
    value: float | None
    evidence_ids: tuple[str, ...] = ()
    note: str = ""


def _band_criterion(
    name: str, value: float | None, evidence: tuple[str, ...],
    low_line: float, high_line: float, invert: bool,
) -> tuple[Intensity, str]:
    """单判据判档。invert=True 表示"低值为强"（如库存天数低=上游强）。

    返回 (对上游议价力的档位贡献, 依据文本)。
    """
    if value is None:
        return Intensity.MID, f"{name}: 无数据，不计票"
    raw = band_by_value(value, low_line, high_line)
    effective = {
        Intensity.HIGH: Intensity.LOW,
        Intensity.MID: Intensity.MID,
        Intensity.LOW: Intensity.HIGH,
    }[raw] if invert else raw
    direction = "利上游" if effective == Intensity.HIGH else (
        "利下游" if effective == Intensity.LOW else "中性")
    return effective, (
        f"{name}={value}（档线 {low_line}/{high_line}）→ {direction}"
    )


def assess(
    criteria: Sequence[CriterionInput],
    thresholds: dict | None = None,
) -> SkillResult:
    """五判据投票 → pass_through 建议区间。

    判档规则：
    - 每条判据独立判档（对"上游议价力"的方向贡献）；
    - 投票：HIGH 票占比 ≥ vote_ratio_for_band(0.5) → 强档；LOW 票过半 → 弱档；
      否则中档（config common section，多数原则）；
    - 缺数据判据不计票但记入 insufficient；
    - 有效票 < evidence_degrade_below(3) → confidence 降一档（拍板点1）；
    - 有效票 = 0 → 拒绝输出（ConfigError 语义：判断依据不存在）。

    result 字段：{"pass_through_band": str, "pass_through_range": (lo, hi),
                 "votes": {...}, "criterion_details": [...]}
    """
    th = thresholds or {}
    if not th:
        th = load_thresholds(".")  # 占位：实际调用必须显式传（测试注 mini dict）
    bp = th.get("bargaining_power") or {}
    common = th.get("common") or {}
    try:
        lines = {
            "cr5": (bp["cr_mid"]["value"], bp["cr_high"]["value"], False),
            "utilization": (bp["utilization_low"]["value"], bp["utilization_high"]["value"], False),
            "gross_margin": (bp["gross_margin_distress"]["value"], bp["gross_margin_healthy"]["value"], False),
            "inventory_days": (bp["inventory_days_low"]["value"], bp["inventory_days_high"]["value"], True),
            # 客户集中度：值高=大客户压价=议价弱。反转判读——
            # v<0.60 → 原始LOW → 有效HIGH（分散=强）；v>0.60 → 原始HIGH → 有效LOW
            "customer_concentration": (bp["customer_concentration_high"]["value"], bp["customer_concentration_high"]["value"], True),
        }
    except KeyError as e:
        raise ConfigError(f"bargaining_power 阈值缺键: {e}") from e

    by_name = {c.name: c for c in criteria}
    votes = {"high": 0, "mid": 0, "low": 0}
    details: list[str] = []
    insufficient: list[str] = []
    evidence: tuple[str, ...] = ()

    for name, (lo, hi, inv) in lines.items():
        c = by_name.get(name)
        if c is None:
            # 判据未提供：视为缺数据
            c = CriterionInput(name=name, value=None)
        if c.value is None:
            insufficient.append(f"{name}: 判据无数据")
            details.append(f"{name}: 无数据（不计票）")
            continue
        band, text = _band_criterion(name, c.value, c.evidence_ids, lo, hi, inv)
        votes[band.value] += 1
        details.append(text)
        evidence = merge_evidence_ids(evidence, c.evidence_ids)

    total_votes = votes["high"] + votes["mid"] + votes["low"]
    if total_votes == 0:
        raise ConfigError(
            "五判据全部无数据：议价能力判断依据不存在，拒绝输出"
            "（这不是降级场景——降级要至少有票）"
        )

    ratio_line = float(common.get("vote_ratio_for_band", {}).get("value", 0.5))
    degrade_below = int(common.get("evidence_degrade_below", {}).get("value", 3))
    if votes["high"] / total_votes >= ratio_line:
        band = Intensity.HIGH
    elif votes["low"] / total_votes >= ratio_line:
        band = Intensity.LOW
    else:
        band = Intensity.MID

    bands_cfg = bp.get("pass_through_bands") or {}
    band_cfg = bands_cfg.get(band.value)
    if band_cfg is None:
        raise ConfigError(f"pass_through_bands 缺 {band.value} 档")
    rng = tuple(band_cfg["value"])

    degrade = total_votes < degrade_below
    conf = confidence_from_status(band, degrade=degrade)

    return SkillResult(
        result={
            "pass_through_band": band.value,
            "pass_through_range": rng,
            "votes": votes,
            "criterion_details": details,
        },
        formula=(
            f"五判据投票：HIGH {votes['high']}/{total_votes}，"
            f"LOW {votes['low']}/{total_votes}；判档 {band.value}；"
            f"建议区间 {list(rng)}（先验兜底，S5 以 params 校准值优先）"
        ),
        assumptions=(
            f"有效判据 {total_votes}/5 条",
            *(f"缺数据: {x}" for x in insufficient),
        ) if insufficient else (f"有效判据 {total_votes}/5 条",),
        evidence_ids=evidence,
        confidence=conf,
        insufficient=tuple(insufficient),
    )

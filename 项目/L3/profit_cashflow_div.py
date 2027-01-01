"""L3/profit_cashflow_div.py — 利润与现金流背离判据（识别"谁先扛不住"）

《架构详解与提升版.md》§2.4（指南示例直接采纳）：

    净利润 > 0 且 经营现金流 < 0     → 报警（利润质量存疑）
    应收增速 > 营收增速 × 1.5        → 报警（可能靠放宽信用换收入）

产业链视角：冲击传导 often 先反映在现金流上再反映在利润表上——
下游企业靠拉长应付账期硬撑时现金流先恶化。本 Skill 是
"谁先扛不住"的先行指标判据。

阈值读 config profit_cashflow_div section（1.5 倍线可审查可调整）。

依赖：L0 / L3._base / 标准库。
"""

from __future__ import annotations

from L0.enums import Confidence
from L3._base import SkillResult, merge_evidence_ids

__all__ = ["check"]


def check(
    net_profit: float | None,
    op_cashflow: float | None,
    revenue_growth: float | None,
    receivable_growth: float | None,
    thresholds: dict | None = None,
    evidence_ids: tuple[str, ...] = (),
) -> SkillResult:
    """两道背离报警（输入 None = 该指标缺数据，跳过并声明）。

    返回 result：{"alerts": [...], "n_alerts": int, "checked": int}
    alerts 元素：{"type": ..., "text": ..., "severity": ...}
    """
    alerts: list[dict] = []
    checked = 0
    insufficient: list[str] = []

    mult = float(
        (thresholds or {}).get("profit_cashflow_div", {})
        .get("receivable_growth_multiplier", {}).get("value", 1.5)
    )

    # ---- 报警1：净利>0 且 经营现金流<0 ----
    if net_profit is not None and op_cashflow is not None:
        checked += 1
        if net_profit > 0 and op_cashflow < 0:
            alerts.append({
                "type": "profit_cashflow_divergence",
                "text": (
                    f"净利润 {net_profit} > 0 而经营现金流 {op_cashflow} < 0："
                    "利润质量存疑——收入可能靠应收/票据堆出来"
                ),
                "severity": "high",
            })
    else:
        insufficient.append("净利/现金流缺一，报警1未执行")

    # ---- 报警2：应收增速 > 营收增速 × mult ----
    if revenue_growth is not None and receivable_growth is not None:
        checked += 1
        if receivable_growth > revenue_growth * mult:
            alerts.append({
                "type": "receivable_overgrowth",
                "text": (
                    f"应收增速 {receivable_growth} 超营收增速 {revenue_growth} "
                    f"的 {mult} 倍：可能靠放宽信用换收入——产业链冲击下"
                    "该主体现金链先于利润恶化"
                ),
                "severity": "mid",
            })
    else:
        insufficient.append("应收/营收增速缺一，报警2未执行")

    n = len(alerts)
    conf = Confidence.LOW if n else Confidence.MID
    return SkillResult(
        result={"alerts": alerts, "n_alerts": n, "checked": checked},
        formula=(
            f"报警1: 净利>0 且 经营现金流<0；报警2: 应收增速 > 营收增速×{mult}"
        ),
        assumptions=(f"执行报警 {checked}/2 道",),
        evidence_ids=merge_evidence_ids(evidence_ids),
        confidence=conf,
        insufficient=tuple(insufficient),
    )

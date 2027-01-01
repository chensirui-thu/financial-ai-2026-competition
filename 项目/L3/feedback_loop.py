"""L3/feedback_loop.py — 二阶反馈环判据（MVP 只做一阶环）

《架构详解与提升版.md》缺陷①的解法：单向链推不出"受益可能自我瓦解"。
三类环（结构与 L1/chains 的反馈边一一对应）：

    需求反噬 demand_backlash：下游涨价→终端需求萎缩→上游需求下降
        结构锚点 demand_feedback 边（电站→组件）
    供给反噬 supply_backlash：上游涨价→复产/扩产→供给回升→价格回落
        结构锚点 capacity_response 自环（硅料→硅料）
    替代反噬 substitution_backlash：涨价→加速替代技术→长期需求结构改变
        结构锚点 substitution_candidate 边（背板→玻璃）

判档规则（读 config feedback_loop section）：
    命中判据数 ≥ strong_required_conditions(3) → 强环
    命中判据数 ≥ mid_required_conditions(2)   → 中环
    否则弱环
判据清单（每环各三条，命中=条件具备）：
    需求环：终端价格敏感 / IRR 已近底线 / 有延迟装机选项
    供给环：行业毛利率超扩产触发线 / 扩产时滞已知 / 资本可得
    替代环：替代技术已量产 / 成本交叉点可见 / 切换成本下降中

触发阈值未校平时的兜底（config trigger_fallback_margin，主观先验）：
只做定性提示，不参与定量（定量必须等 params 的 loop: 参数校准）。

依赖：L0 / L3._base / 标准库。结构识别输入由调用方（S4）从
chain_query.feedback_edges() 取好传入。
"""

from __future__ import annotations

from typing import Sequence

from L0.enums import Confidence, FeedbackType, Intensity
from L3._base import SkillResult, ConfigError, merge_evidence_ids

__all__ = ["LoopInput", "detect"]

_LOOP_CRITERIA: dict[FeedbackType, tuple[str, str, str]] = {
    FeedbackType.DEMAND_BACKLASH: (
        "终端价格敏感（弹性参数已校准或方向明确）",
        "终端收益率已近投资底线（IRR 缓冲薄）",
        "装机可延迟（项目储备存在弹性）",
    ),
    FeedbackType.SUPPLY_BACKLASH: (
        "行业毛利率超过扩产触发线",
        "扩产时滞已知（决策→投产周期可估）",
        "资本可得（融资环境允许扩产）",
    ),
    FeedbackType.SUBSTITUTION_BACKLASH: (
        "替代技术已量产（非实验室阶段）",
        "成本交叉点可见（替代路线成本接近）",
        "切换成本下降中（工艺成熟度提升）",
    ),
}


def detect(
    loop_type: FeedbackType,
    path: Sequence[str],
    triggered_criteria: Sequence[str],
    evidence_ids: Sequence[str],
    time_lag: str = "mid",
    trigger_params_calibrated: bool = False,
    thresholds: dict | None = None,
    fallback_margin_hit: bool | None = None,
) -> SkillResult:
    """识别一条反馈环并判强度档。

    参数
    ----
    path : 环环节序列（首尾相接，含回边；来自 chain_query 的反馈边结构）
    triggered_criteria : 命中的判据文本（S4 按证据判定后传入）
    trigger_params_calibrated : loop: 参数是否已校准
        False 时只出定性档位，不出定量触发条件（兜底先验只做提示）
    fallback_margin_hit : 行业毛利率是否超过主观先验触发线
        （仅 params 未校准时用于定性提示；True 时强度 +1 档）

    返回 result：{"strength": str, "self_dissolving": bool,
                  "quantified": bool, "criteria_hit": [...]}
    """
    if len(path) < 2 or path[0] != path[-1]:
        raise ValueError(
            f"反馈环 path 必须首尾闭合且 ≥2 节点（L0 FeedbackLoop 纪律）: {path!r}"
        )
    criteria_known = _LOOP_CRITERIA[loop_type]
    hits = [c for c in triggered_criteria if c in criteria_known]
    unknown = [c for c in triggered_criteria if c not in criteria_known]
    if unknown:
        raise ConfigError(f"未知判据（不在 {loop_type.value} 判据清单）: {unknown}")

    fl = (thresholds or {}).get("feedback_loop") or {}
    strong_n = int(fl.get("strong_required_conditions", {}).get("value", 3))
    mid_n = int(fl.get("mid_required_conditions", {}).get("value", 2))

    if len(hits) >= strong_n:
        strength = Intensity.HIGH
    elif len(hits) >= mid_n:
        strength = Intensity.MID
    else:
        strength = Intensity.LOW

    # 兜底先验：params 未校准但主观触发线命中 → 强度升一档（仅定性提示）
    fallback_used = False
    if not trigger_params_calibrated and fallback_margin_hit:
        if strength == Intensity.LOW:
            strength = Intensity.MID
        elif strength == Intensity.MID:
            strength = Intensity.HIGH
        fallback_used = True

    # 自我瓦解判定：强环 + 需求/供给/替代任一反噬路径闭合
    # （弱环不足以瓦解主结论；中环列为风险提示）
    self_dissolving = strength == Intensity.HIGH

    conf = {
        Intensity.HIGH: Confidence.MID,   # 强环给 mid 上限：结构确定、时点难定
        Intensity.MID: Confidence.MID,
        Intensity.LOW: Confidence.LOW,
    }[strength]
    if not trigger_params_calibrated:
        # 未校准：环存在性可信，触发时点不可信
        from L3._base import degrade_confidence
        conf = degrade_confidence(conf)

    return SkillResult(
        result={
            "strength": strength.value,
            "self_dissolving": self_dissolving,
            "quantified": trigger_params_calibrated,
            "criteria_hit": hits,
            "path": list(path),
            "loop_type": loop_type.value,
            "time_lag": time_lag,
        },
        formula=(
            f"判据命中 {len(hits)}/{len(criteria_known)} → "
            f"强度 {strength.value}（档线 {mid_n}/{strong_n}）"
            + ("；主观先验兜底升档（仅定性）" if fallback_used else "")
        ),
        assumptions=(
            f"环路径: {' → '.join(path)}",
            "触发参数未校准：仅定性档位，不参与定量测算"
            if not trigger_params_calibrated else "触发参数已校准",
        ),
        evidence_ids=merge_evidence_ids(evidence_ids),
        confidence=conf,
        insufficient=() if trigger_params_calibrated else (
            "loop: 触发阈值/时滞参数未校准",),
    )

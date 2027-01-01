"""L3/historical_analogy.py — 可比历史事件匹配判据

《架构详解与提升版.md》§2.6：历史不会重复，只列相似点不列差异点，
就是拿类比当证据。**强制输出"本次与历史的关键差异"**——这是灵魂。

三要素对齐（全对上才算可比）：
    冲击类型（价格/数量/成本 × 方向）
    环节位置（震中在链上的位置与主链方向）
    当时供需格局（过剩/紧平衡/短缺）

匹配规则：
    三要素全中 → comparable（可作为对照组构造 baseline）
    两项命中 → partial（只能定性参照，禁止进定量）
    ≤ 一项   → not_comparable（拒绝类比）

差异清单为必填输出：即使 fully comparable，也要列出至少一条差异
（时间背景/政策环境/格局演化）——没有差异的类比不存在。

依赖：L0 / L3._base / 标准库。
"""

from __future__ import annotations

from typing import Sequence

from L0.enums import Confidence
from L3._base import SkillResult, merge_evidence_ids

__all__ = ["match_analogy"]

#: 三要素键
_ELEMENTS = ("shock_type", "segment_position", "supply_demand_regime")


def match_analogy(
    current: dict,
    candidate: dict,
    key_differences: Sequence[str],
    evidence_ids: Sequence[str] = (),
) -> SkillResult:
    """匹配当前事件与历史候选事件。

    参数
    ----
    current / candidate : 三要素描述 dict（键见 _ELEMENTS；
        candidate 来自语料库中冻结的历史事件档案）
    key_differences : 本次与历史的关键差异（**必填**——空则 ConfigError，
        "只列相似点不列差异点=拿类比当证据"是本 Skill 明令禁止的）

    返回 result：{"comparability": str, "matched": [...], "differences": [...]}
    """
    if not key_differences:
        raise ValueError(
            "key_differences 必填：没有差异清单的类比不成立"
            "（历史不会简单重复——这是本判据的灵魂）"
        )

    matched: list[str] = []
    unmatched: list[str] = []
    for k in _ELEMENTS:
        cv, hv = current.get(k), candidate.get(k)
        if cv is not None and cv == hv:
            matched.append(k)
        else:
            unmatched.append(k)

    n = len(matched)
    if n == 3:
        comparability = "comparable"
        conf = Confidence.MID
    elif n == 2:
        comparability = "partial"
        conf = Confidence.LOW
    else:
        comparability = "not_comparable"
        conf = Confidence.LOW

    return SkillResult(
        result={
            "comparability": comparability,
            "matched": matched,
            "unmatched": unmatched,
            "differences": list(key_differences),
        },
        formula=(
            f"三要素对齐 {n}/3（{'、'.join(matched) or '无'}命中）→ "
            f"{comparability}；"
            + ("可作对照构造 baseline" if comparability == "comparable"
               else "禁止进定量"
               + ("（仅定性参照）" if comparability == "partial" else "（拒绝类比）"))
        ),
        assumptions=tuple(f"关键差异: {d}" for d in key_differences),
        evidence_ids=merge_evidence_ids(evidence_ids),
        confidence=conf,
        insufficient=(),
    )

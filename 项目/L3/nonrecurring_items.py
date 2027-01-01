"""L3/nonrecurring_items.py — 非经常性损益识别判据

《架构详解与提升版.md》§2.5：产业链冲击影响的是主业盈利，
用"归母净利润"直接测算会被一次性项目污染。

产能出清期的特殊纪律：固定资产减值是"非经常的"（按会计分类），
但恰是产能出清的会计确认——**单独识别而非简单剔除**：
剔除后主业干净，但减值本身是冲击影响的证据，须留档进报告。

识别规则（项目类型 → 分类）：
    剔除类    政府补助 / 资产处置损益 / 公允价值变动 / 债务重组
    单列类    固定资产减值（产能出清会计确认——剔除但留痕）
    保留类    主营相关（不在此 Skill 范围）

依赖：L0 / L3._base / 标准库。
"""

from __future__ import annotations

from typing import Sequence

from L0.enums import Confidence
from L3._base import SkillResult, merge_evidence_ids

__all__ = ["clean_profit"]

#: 项目分类表（term → 处置）
_EXCLUDE = ("政府补助", "资产处置", "公允价值变动", "债务重组", "汇兑损益")
_SEPARATE = ("固定资产减值", "资产减值", "存货跌价")


def clean_profit(
    net_profit: float,
    items: Sequence[tuple[str, float]],
    evidence_ids: Sequence[str] = (),
) -> SkillResult:
    """归母净利润 → 主业利润（剔除非经常 + 减值单列留痕）。

    参数
    ----
    items : [(项目名, 金额)] 非经常项目清单（金额符号：增利为正）

    返回 result：{"core_profit": float, "excluded": {...},
                  "separated": {...}, "core_margin_note": str}
    """
    excluded: dict[str, float] = {}
    separated: dict[str, float] = {}
    unknown: list[str] = []

    for name, amount in items:
        if any(k in name for k in _EXCLUDE):
            excluded[name] = amount
        elif any(k in name for k in _SEPARATE):
            separated[name] = amount
        else:
            unknown.append(name)

    total_excl = sum(excluded.values())
    total_sep = sum(separated.values())
    core = net_profit - total_excl - total_sep

    note = ""
    if separated:
        note = (
            f"减值 {total_sep} 已从主业利润剔除，但作为产能出清的会计确认"
            "单独留痕（冲击影响的证据，进报告第五/七章）——禁止简单丢弃"
        )

    return SkillResult(
        result={
            "core_profit": core,
            "excluded": excluded,
            "separated": separated,
            "unknown_items": unknown,
        },
        formula="主业利润 = 归母净利 − Σ剔除类 − Σ减值类（减值单列留痕）",
        assumptions=(
            f"剔除类合计 {total_excl}；减值类合计 {total_sep}",
            note,
        ) + ((f"未识别项目: {unknown}（保守起见未动，人工核对）",) if unknown else ()),
        evidence_ids=merge_evidence_ids(evidence_ids),
        confidence=Confidence.MID if not unknown else Confidence.LOW,
        insufficient=() if not unknown else (f"{len(unknown)} 个未识别项目",),
    )

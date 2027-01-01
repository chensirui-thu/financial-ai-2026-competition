"""L3/boundary_checks.py — 结论失效条件判据（直接对应评分点4）

《架构详解与提升版.md》§2.7 四类必查：

    时效  政策是"已落地"还是"仅倡议"还是"仅预期"
          （certainty ∈ announced/effective/enforced 直查）
    口径  结论依赖哪个口径，换口径是否成立
          （收集测算用过的 caliber，标出换算关系与风险）
    反方  有没有对冲因素（强制项——S3 反方证据是否被吸收）
    范围  适用于哪些环节、哪类企业（龙头与二三线方向可能相反）

零案例依赖：全部输入来自运行时的既有结构（EventCard.certainty /
QuantResult.params_used[].caliber / CounterView.disposition），
现在写完就是完整体。

依赖：L0 / L3._base / 标准库。
"""

from __future__ import annotations

from typing import Sequence

from L0.enums import Certainty, Confidence
from L0.event import EventCard
from L3._base import SkillResult, merge_evidence_ids

__all__ = ["check_boundaries"]

#: 时效性风险文本（certainty → 边界声明素材）
_TIMELINESS_TEXT = {
    Certainty.ANNOUNCED: (
        "事件仅为公告/倡议，无强制力——结论在'自愿执行'假设下成立；"
        "若执行率不及预期，冲击幅度应向下修正"
    ),
    Certainty.EFFECTIVE: (
        "事件已生效但存在执行弹性——结论假设执行到位；"
        "执行缓冲期内的实际影响可能滞后显现"
    ),
    Certainty.ENFORCED: (
        "事件强制执行——时效风险最低；"
        "仍需关注执行细则修订与过渡期安排"
    ),
}


def check_boundaries(
    event: EventCard,
    calibers_used: Sequence[str] = (),
    counter_views_dispositions: Sequence[str] = (),
    scope_segments: Sequence[str] = (),
    scope_firm_tiers: Sequence[str] = (),
    reversibility_note: str | None = None,
) -> SkillResult:
    """四类必查 → 边界声明条目清单（S7 第七章直接消费）。

    参数
    ----
    calibers_used : 测算实际用过的口径列表（来自 QuantResult.params_used
        的 caliber 汇总；口径混用风险在此显式声明）
    counter_views_dispositions : 反方观点处理结果列表
        （absorbed / rejected_with_reason / open；存在 open = 反方未吸收）
    scope_segments / scope_firm_tiers : 结论适用的环节与企业梯队范围
    reversibility_note : 可逆性补充说明（EventCard.reversibility 之外）
    """
    boundaries: list[str] = []
    assumptions: list[str] = []

    # ---- 1. 时效 ----
    timeliness = _TIMELINESS_TEXT[event.certainty]
    boundaries.append(f"【时效】{timeliness}")
    if event.certainty == Certainty.ANNOUNCED:
        assumptions.append("事件按公告内容执行（无强制力保证）")

    # ---- 2. 口径 ----
    unique_calibers = list(dict.fromkeys(calibers_used))
    if unique_calibers:
        boundaries.append(
            f"【口径】结论依赖口径: {'、'.join(unique_calibers)}——"
            "换口径（如现金成本↔营业成本、名义↔有效产能）时幅度需重算，"
            "方向可能不变但量级不可比"
        )
    else:
        boundaries.append("【口径】本次测算未涉及多口径换算")

    # ---- 3. 反方（强制项）----
    dispositions = list(counter_views_dispositions)
    open_views = [d for d in dispositions if d == "open"]
    if not dispositions:
        boundaries.append(
            "【反方】⚠️ 无反方观点记录——按架构纪律反方证据为强制采集项，"
            "本项缺失本身即边界（结论未经受反方质询）"
        )
    elif open_views:
        boundaries.append(
            f"【反方】存在 {len(open_views)} 条未吸收的开放分歧"
            "（open）——该部分结论并列展示未选边，采纳前须自行裁断"
        )
    else:
        boundaries.append(
            "【反方】全部反方观点已吸收或有理由驳回"
            f"（{len(dispositions)} 条，无 open 项）"
        )

    # ---- 4. 范围 ----
    seg_txt = "、".join(scope_segments) if scope_segments else "（未声明，默认全链）"
    tier_txt = "、".join(scope_firm_tiers) if scope_firm_tiers else "（未声明，默认环节级结论）"
    boundaries.append(
        f"【范围】适用环节: {seg_txt}；适用企业梯队: {tier_txt}——"
        "环节级结论外推到一体化企业需先做对冲调整（内部传导≠市场传导）"
    )
    if reversibility_note:
        boundaries.append(f"【可逆性】{reversibility_note}")
    boundaries.append(
        f"【可逆性】事件可逆性={event.reversibility.zh}"
        + ("（易回摆：结论时效进一步收窄）" if event.reversibility.value == "high" else "")
    )

    return SkillResult(
        result={"boundaries": boundaries, "n_items": len(boundaries)},
        formula="四类必查（时效/口径/反方/范围）+ 可逆性补充，逐条生成边界声明",
        assumptions=tuple(assumptions) or ("四类必查全部执行",),
        evidence_ids=merge_evidence_ids(event.source_ids),
        confidence=Confidence.MID,  # 边界声明是确定性规则输出
        insufficient=() if dispositions else ("反方观点未采集",),
    )

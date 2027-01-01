"""L5/s0_event_parse.py — S0 事件解析：自然语言事件 → EventCard

三段式（《架构详解与提升版.md》§1.3 统一写法）：
  ① 确定性段：从 ctx.raw_event_text + deps["event_card"]（由入口程序
     或 L0 结构化输入提供）构造 EventCard——骨架期事件卡由调用方以
     L0 契约传入（真实运行时由 L4+提示词抽取，字段校验走 L0，本状态
     只做组装与出口断言，不做语义判断）；
  ② 语言组织段：LLM 按 s0_narrative 组织摘要（数值照抄）；
  ③ 组装 StepResult：claim_type=FACT（事件本身是既成事实）、
     evidence_ids = 事件来源证据。

出口断言（fail-fast）：
  - EventCard 缺失 / source_ids 为空 → StepError（全链源头禁止零证据）。
"""

from __future__ import annotations

from L0.enums import ClaimType, Confidence
from L5.base import Context, StepError, StepResult

STEP = "S0"


def run(ctx: Context, llm, deps: dict) -> StepResult:
    # ---- ① 确定性段 ----
    card = deps.get("event_card") or ctx.event_card
    if card is None:
        raise StepError(
            STEP, "事件卡缺失：S0 需要 deps['event_card']（L0 EventCard 结构）")
    if not card.source_ids:
        raise StepError(
            STEP, "事件卡 source_ids 为空——全链源头禁止零证据（L0 v1.1 纪律）",
            rollback_to=None)  # 无处可退：输入本身不合格
    ctx.event_card = card
    ctx.domain = card.domain

    # ---- ② 语言组织段（可选增强：LLM 挂了也能出结构结果）----
    narrative = ""
    try:
        out = llm.complete("s0_narrative", ctx={
            "event": {
                "title": card.title,
                "event_type": card.event_type,
                "certainty": card.certainty.value,
                "reversibility": card.reversibility.value,
                "occurred_at": card.occurred_at.isoformat(),
                "scope": card.scope,
            },
        })
        narrative = out.get("narrative", "")
    except Exception:  # LLM 失败不阻塞确定性结果（Mock/断网场景）
        narrative = f"事件「{card.title}」（{card.event_type}，{card.certainty.zh}）"

    # ---- ③ 组装 ----
    return StepResult(
        step=STEP, ok=True, data=card, narrative=narrative,
        evidence_ids=tuple(card.source_ids),
        claim_type=ClaimType.FACT,       # 事件本身是既成事实
        confidence=Confidence.MID,
        warnings=(),
    )

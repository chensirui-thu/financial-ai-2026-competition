"""L5/s1_shock_quantify.py — S1 冲击量化：EventCard → ShockVector（MVP 三必保之一）

三段式：
  ① 确定性段：
     a. 调 L3 shock_transform.infer_event_semantics——**事件文本 → 冲击
        类型与方向**（声明式规则表；deps["shock_type"]/["shock_direction"]
        显式声明优先）。
        2026-09-28 修复（用户纠查"减产为什么利空？"）：此前类型写死
        PRICE、方向默认 -1——"减产"被当"价格变动"且方向默认利空，
        报告里的"利空"是**默认值而非判断**。现在语义未判定（无规则命中
        或有歧义）→ 不产向量、如实声明，禁止默认值硬凑；
     b. 调 L3 shock_transform.quantify——事件卡 + 事件携带数值
        （EventNumber，必带 E-id）转冲击向量；certainty→区间宽度/置信度
        映射读 L1 config（enforced 窄 / announced 宽+低置信）；
        无可量化数值 → 如实进 unquantifiable，禁止硬凑；
  ② 语言组织段：LLM 组织冲击说明（数值照抄；方向语义显式注明"对震中
     环节"而非价格涨跌）；
  ③ 组装 StepResult：claim_type=INFERENCE、evidence 挂冲击依据。

出口断言：至少一条 ShockVector 或显式 unquantifiable 声明——
两者都无 = S1 没干活，fail-fast。
"""

from __future__ import annotations

from L0.enums import ClaimType, Confidence
from L5.base import Context, StepError, StepResult
from L3 import shock_transform
from L3._base import load_thresholds

STEP = "S1"

#: 幅度基础半宽（%）：事件数值直接可用时以数值为中心；
#: 无数值仅有方向时进 unquantifiable（骨架期纪律）
_BASE_WIDTH_PCT = 5.0

#: 方向展示短名（对震中环节的语义，不是价格涨跌）
_DIR_ZH = {1: "利好", -1: "利空", None: "未判定"}


def run(ctx: Context, llm, deps: dict) -> StepResult:
    card = ctx.event_card
    if card is None:
        raise StepError(STEP, "上游缺事件卡（S0 未执行？）", rollback_to="S0")

    thresholds = deps.get("thresholds") or load_thresholds(deps["l1_root"])

    # ---- ①a. 语义推导：类型与方向（无默认值；显式声明优先）----
    sem = shock_transform.infer_event_semantics(
        card,
        explicit_shock_type=deps.get("shock_type"),
        explicit_direction=deps.get("shock_direction"),
    )
    warnings: list[str] = []
    if sem.shock_type is None or sem.direction is None:
        warnings.append(f"事件语义未判定：{sem.basis}")

    kn = card.key_numbers[0] if card.key_numbers else None
    target = deps.get("target_segment", "seg_unspecified")

    # ---- ①b. 冲击向量（Skill 判据；三个分支落地）----
    if sem.shock_type is None or sem.direction is None:
        # 语义未判定 → 不产向量（禁止默认值硬凑；请显式声明或完善事件描述）
        res = shock_transform.quantify(
            event=card, shock_type=None, direction=None,
            point_estimate=None, base_width_pct=_BASE_WIDTH_PCT,
            target_segment=target,
            evidence_ids=tuple(card.source_ids),
            thresholds=thresholds,
            shock_id="SH001",
        )
        vectors = []
        unq_records = [{
            "aspect": "冲击类型与方向",
            "reason": sem.basis,
            "treatment": ("请显式声明 --shock-type/--shock-direction，"
                          "或在事件描述中使用可识别表述；"
                          "本条列入边界声明，不进测算"),
        }]
    elif kn is None:
        # 语义已判定但无效值 → 如实声明 unquantifiable
        res = shock_transform.quantify(
            event=card, shock_type=sem.shock_type, direction=sem.direction,
            point_estimate=None, base_width_pct=_BASE_WIDTH_PCT,
            target_segment=target,
            evidence_ids=tuple(card.source_ids),
            thresholds=thresholds,
            shock_id="SH001",
        )
        warnings.append("事件无可挂证据的量化数值：全量进 unquantifiable（禁止硬凑）")
        vectors = []
        unq_records = [{
            "aspect": f"{card.event_type} 的 {sem.shock_type.zh}幅度",
            "reason": "无可挂证据的量化依据（语料无测算/无先例）",
            "treatment": "列入边界声明，仅方向性提示，不进测算",
        }]
    else:
        # 用事件数值做点估计（evidence 已由 L0 EventNumber 强制挂 E-id）；
        # 语义依据进 transform_chain（逐环留痕纪律）
        res = shock_transform.quantify(
            event=card, shock_type=sem.shock_type, direction=sem.direction,
            point_estimate=float(kn.value), base_width_pct=_BASE_WIDTH_PCT,
            target_segment=target,
            evidence_ids=(kn.evidence_id,),
            magnitude_unit=kn.unit,
            caliber=kn.caliber,
            transform_chain=[sem.basis],
            thresholds=thresholds,
            shock_id="SH001",
        )
        vectors = [res.result] if res.result is not None else []
        unq_records = []

    ctx.shock_vectors = vectors
    ctx.run_meta["s1_unquantifiable"] = unq_records
    ctx.run_meta["s1_semantics"] = {
        "shock_type": sem.shock_type.value if sem.shock_type else None,
        "direction": sem.direction,
        "direction_zh": _DIR_ZH[sem.direction],
        "basis": sem.basis,
        "rule_id": sem.rule_id,
    }

    # ---- ② 语言组织段 ----
    narrative = ""
    try:
        payload = {
            "certainty": card.certainty.value,
            "confidence": res.confidence.value,
            "formula": res.formula,
        }
        if vectors:
            sv = vectors[0]
            payload["magnitude"] = [sv.magnitude_low, sv.magnitude_high]
            payload["unit"] = sv.magnitude_unit
            payload["shock_type"] = sv.shock_type.value
            payload["direction_note"] = (
                f"对震中环节{_DIR_ZH[sv.direction]}"
                "（方向语义：对目标环节的影响方向，不是价格涨跌）")
        else:
            payload["unquantifiable"] = unq_records
            payload["semantics_basis"] = sem.basis
        out = llm.complete("s1_narrative", ctx={"shock": payload})
        narrative = out.get("narrative", "")
    except Exception:
        narrative = res.formula  # 兜底：Skill 公式文本本身就是合格叙述

    # ---- ③ 组装 ----
    has_vector = bool(vectors)
    has_unq = bool(unq_records)
    if not (has_vector or has_unq):
        raise StepError(STEP, "既无冲击向量也无 unquantifiable 声明——S1 空转")

    return StepResult(
        step=STEP, ok=True, data=vectors, narrative=narrative,
        evidence_ids=tuple(res.evidence_ids),
        claim_type=ClaimType.INFERENCE,
        confidence=res.confidence if has_vector else Confidence.LOW,
        warnings=tuple(warnings),
    )

"""L5/s5_quantify.py — S5 量化测算：有值即测算、无值拒绝（MVP 三必保之三）

三段式：
  ① 确定性段：对每条非阻断路径尝试测算——
     走 L2 ChainQuery.require_param 取 cost_share / pass_through：
     - **无值（uncalibrated，value=null）→ UncalibratedParamError 被
       捕获并如实记录进 ctx.quant_refusals（"无数据拒绝计算"的管道级
       留痕，报告第八章消费）**；
     - 有值（calibrated / prior_uncalibrated）→ 调 L3
       pass_through.margin_sensitivity 产出 QuantResult（参数状态原样
       进快照——先验/弱源标记由报告披露，不拦计算；2026-09-25 修订）；
  ② 语言组织：LLM 组织测算说明（或拒绝原因说明）；
  ③ 组装：测算数字全部来自 Skill 纯函数（本状态零算术）。

baseline 纪律：已校准分支必须构造 Baseline（无冲击对照）——
QuantResult.baseline 必填是 L0 契约，没有对照的"影响多大"无从谈起。
"""

from __future__ import annotations

from datetime import date

from L0.enums import ClaimType, Confidence, Horizon, QuantMethod, ShockType
from L0.quant import Baseline, ParamUsage, QuantResult
from L2.chain_query import ChainQuery, UncalibratedParamError
from L3 import pass_through as pt_skill
from L5.base import Context, StepError, StepResult

STEP = "S5"


def run(ctx: Context, llm, deps: dict) -> StepResult:
    if not ctx.conduction_paths:
        raise StepError(STEP, "上游缺传导路径（S4 未执行？）", rollback_to="S4")
    cq: ChainQuery | None = deps.get("chain_query")
    if cq is None and deps.get("l1_root"):
        cq = ChainQuery(deps["l1_root"])  # S5 自建（与 S2 同源 L1）
    card = ctx.event_card
    ev_ids = tuple(e.id for e in ctx.evidences) or tuple(card.source_ids)

    refusals: list[dict] = []
    results: list[QuantResult] = []
    q_seq = 0

    # 拒绝原因按类型分类（2026-09-26）："参数无值"与"值域越界"是
    # 完全不同的两类问题（前者缺证据需补采、后者数据可疑需复核），
    # 每类在 refuse 条目里带 kind 字段标记，告警与报告分开陈述。

    # 冲击类型防线（2026-09-28，用户纠查"减产为什么按价格算"）：
    # margin_sensitivity 的自变量是**价格变动**——只有价格冲击（以及
    # 语义为"价格目标"的挺价类政策）的事件数值才可直接代入；
    # 数量/成本冲击的数值（"减产20%"= 产量降幅）与价格变动之间隔着
    # 供需弹性（未接线），直接套用是把"量"当"价"算——如实拒绝，
    # 列入待接线清单（不硬算）。
    sv0 = ctx.shock_vectors[0] if ctx.shock_vectors else None

    for cp in ctx.conduction_paths:
        if cp.is_blocked:
            refusals.append({
                "path": cp.id,
                "kind": "参数无值",
                "reason": "转嫁率无值（未校准）：require_param 拒绝计算"
                          "（无数据不硬算）",
                "param_keys": [
                    f"edge:{a}->{b}.pass_through"
                    for a, b in zip(cp.path, cp.path[1:])
                ],
            })
            continue
        if cq is None or len(cp.path) < 2 or not ctx.shock_vectors:
            refusals.append({
                "path": cp.id,
                "kind": "其他",
                "reason": "ChainQuery 或冲击向量缺失：无法测算（骨架降级）",
            })
            continue
        if sv0 is not None and sv0.shock_type != ShockType.PRICE:
            refusals.append({
                "path": cp.id,
                "kind": "类型未接线",
                "reason": (
                    f"冲击类型为{sv0.shock_type.zh}，事件数值（"
                    f"{sv0.magnitude_low}～{sv0.magnitude_high}"
                    f"{sv0.magnitude_unit}）是"
                    f"{'产量变动' if sv0.shock_type.value == 'quantity' else '成本变动'}"
                    "，不能直接代入价格-毛利率公式（量→价的弹性链未接线）"
                    "——如实拒绝，不把量当价算"),
                "param_keys": [],
            })
            continue

        a, b = cp.path[0], cp.path[1]
        try:
            cs_rec = cq.require_param(f"edge:{a}->{b}.cost_share", chain_id=card.domain)
            pt_rec = cq.require_param(f"edge:{a}->{b}.pass_through", chain_id=card.domain)
        except UncalibratedParamError as e:
            refusals.append({
                "path": cp.id,
                "kind": "参数无值",
                "reason": f"require_param 拒绝：{e}",
            })
            continue

        # ---- 有值分支：数字全部来自 Skill 纯函数 ----
        # 值域防线（2026-09-25）：闸门放开后，超出金融合理值域的参数
        # （如 pass_through > 1）会被 Skill 拦截——管道不崩，如实记
        # refusal 并转人工复核（"数据有问题也不硬算"）。
        #
        # 证据锚点纪律（2026-09-29 用户纠查"引用滥挂成灾"）：
        # 测算的证据 = **本次用到的参数各自的溯源证据**（并集，去重）；
        # 参数无溯源（先验值）→ 该部分为空——不再挂全量清单
        # （此前 Q001 挂着 8 个与本次测算无关的 E 号）。
        q_ev: list[str] = []
        for _e in (list(cs_rec.evidence_ids) + list(pt_rec.evidence_ids)):
            if _e not in q_ev:
                q_ev.append(_e)
        sv = ctx.shock_vectors[0]
        try:
            pt_res = pt_skill.margin_sensitivity(
                cost_share=cs_rec.value,
                price_change_pct=(sv.magnitude_low, sv.magnitude_high),
                pass_through=(pt_rec.value, pt_rec.value),
                evidence_ids=tuple(q_ev),
            )
        except ValueError as e:
            refusals.append({
                "path": cp.id,
                "kind": "值域越界",
                "reason": f"参数超出值域：{e}——请复核数据"
                          f"（{cs_rec.param_key}={cs_rec.value}，"
                          f"{pt_rec.param_key}={pt_rec.value}）",
                "param_keys": [cs_rec.param_key, pt_rec.param_key],
            })
            continue
        q_seq += 1
        delta = pt_res.result["margin_delta"]
        # 超额转嫁标记进 limitations（2026-09-26）：报告须如实披露
        # "本环节不仅全额转嫁还额外加价"（值域已放宽至 2.0，护栏内合法）
        extra_limits: list[str] = []
        if pt_res.result.get("over_passthrough"):
            extra_limits.append(
                f"⚠ 超额转嫁（pass_through={pt_rec.value}>1）：本环节不仅全额"
                "转嫁上游涨价还额外加价，毛利变动可能为正——须以供需紧张/"
                "议价强势的证据支撑该假设")
        results.append(QuantResult(
            id=f"Q{q_seq:03d}",
            target=b,
            metric="毛利率变动（区间，pp）",
            method=QuantMethod.SENSITIVITY,
            formula=pt_res.formula,
            params_used=[
                ParamUsage(
                    param_key=cs_rec.param_key, value=cs_rec.value,
                    status=cs_rec.status, evidence_ids=list(cs_rec.evidence_ids),
                    as_of=cs_rec.as_of or date(2026, 6, 30)),
                ParamUsage(
                    param_key=pt_rec.param_key, value=pt_rec.value,
                    status=pt_rec.status, evidence_ids=list(pt_rec.evidence_ids),
                    as_of=pt_rec.as_of or date(2026, 6, 30)),
            ],
            result_low=delta[0], result_high=delta[1], result_unit="pp",
            baseline=Baseline(
                description=f"无此冲击：{b} 环节毛利率维持基准（转嫁率不变假设）",
                construction="反事实对照（价格变动归零）",
                value=None, value_unit=None,
                evidence_ids=list(q_ev),
            ),
            horizon=Horizon.SHORT,
            limitations=(
                "区间为端点包络（保守估计，非概率区间）",
                "转嫁率为点估计代入（bargaining_power 完整区间待 S4 层级维扩展）",
                *extra_limits,
            ),
            evidence_ids=list(q_ev),
        ))

    ctx.quant_results = results
    ctx.quant_refusals = refusals

    # ---- ② 语言组织 ----
    narrative = ""
    try:
        out = llm.complete("s5_narrative", ctx={"quant": {
            "n_results": len(results),
            "n_refusals": len(refusals),
            "refusal_reasons": [r["reason"] for r in refusals[:3]],
        }})
        narrative = out.get("narrative", "")
    except Exception:
        narrative = (
            f"量化测算：完成 {len(results)} 项，因无数据拒绝 {len(refusals)} 项"
            "（无数据不硬算——如实进报告）"
        )

    # ---- ③ 组装 ----
    if not results and not refusals:
        raise StepError(STEP, "既无测算结果也无拒绝记录——S5 空转")

    # 告警按类型分开（2026-09-26）："无数据"与"值域越界"是完全不同的
    # 问题（前者缺证据、后者数据可疑），合并成一句会误导排查方向
    by_kind: dict[str, int] = {}
    for r in refusals:
        by_kind[r.get("kind", "其他")] = by_kind.get(r.get("kind", "其他"), 0) + 1
    warn_parts = [f"{k} {v} 条" for k, v in sorted(by_kind.items())]

    return StepResult(
        step=STEP, ok=True,
        data={"results": len(results), "refusals": len(refusals),
              "refusals_by_kind": by_kind},
        narrative=narrative,
        evidence_ids=ev_ids,
        claim_type=ClaimType.INFERENCE,
        confidence=Confidence.MID if results else Confidence.LOW,
        warnings=(f"拒绝计算 {len(refusals)} 条（{'；'.join(warn_parts)}）",)
        if refusals else (),
    )

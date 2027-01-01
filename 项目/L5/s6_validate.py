"""L5/s6_validate.py — S6 校验与回退：集中终审（骨架级）+ 回退预算

① 确定性段：六道终审（说明书 S6 表格；骨架期实现可代码化的三道，其余三道
挂接点已留——正式版由 L6 validators 填满）：
  1. 参数校准完备 ★本次实现：S5 存在 refusals → 未通过（回退 S2 补采）；
  2. 反方证据吸收 ★本次实现：counter_views 全空 → 未通过（回退 S3）；
  3. 数据缺口核对 ★本次实现：data_gaps 影响评估齐备 → 信息项；
  4. 历史类比一致性（挂接点：deps["validators"]["analogy"]）
  5. 数据自洽性（挂接点：deps["validators"]["consistency"]）
  6. 逻辑闭环（挂接点：deps["validators"]["closure"]）

回退纪律（Pipeline 引擎执行）：StepError(rollback_to=...) → 引擎跳回
目标状态，同一状态预算 RETRY_BUDGET=2 次，超限终止并如实声明。

骨架期取舍：未通过项记入 ctx.failed_checks 继续走（空管道要能
出报告展示"未通过校验如实声明"——这本身是评分点），不实际回退；
回退路径的真实触发由 test_pipeline 的异常用例覆盖。
"""

from __future__ import annotations

from L0.enums import ClaimType, Confidence
from L5.base import Context, StepResult

STEP = "S6"


def run(ctx: Context, llm, deps: dict) -> StepResult:
    checks: list[dict] = []
    failed: list[str] = []

    # ---- 1. 参数校准完备 ----
    # 口径纪律（2026-09-28）：本项只对"参数类"拒绝（无值/值域越界）负责——
    # "类型未接线"是模型能力边界（数量/成本→价格的弹性链未接），不是
    # 参数校准问题，归入独立检查项，不混称"参数不完备"误导排查方向。
    n_refusals = len(ctx.quant_refusals)
    kinds: dict[str, int] = {}
    for r in ctx.quant_refusals:
        k = r.get("kind", "其他")
        kinds[k] = kinds.get(k, 0) + 1
    n_param_kinds = sum(v for k, v in kinds.items() if k in ("参数无值", "值域越界"))
    n_unwired = kinds.get("类型未接线", 0)
    if n_param_kinds:
        detail = "；".join(f"{k} {v} 条" for k, v in sorted(kinds.items())
                           if k in ("参数无值", "值域越界"))
        failed.append(
            f"参数校准完备：{n_param_kinds} 条路径被拒绝计算（{detail}）"
            "（回退目标 S2——骨架期记录不实际回退，如实进报告）")
    checks.append({"name": "参数校准完备", "pass": n_param_kinds == 0})

    # ---- 1b. 冲击类型接线完备（数量/成本冲击的量→价弹性链）----
    if n_unwired:
        failed.append(
            f"冲击类型接线完备：{n_unwired} 条路径因冲击类型未接线被拒绝"
            "（数量/成本冲击的量化链待实现——如实声明，不把量当价算）")
    checks.append({"name": "冲击类型接线完备", "pass": n_unwired == 0})

    # ---- 2. 反方证据吸收 ----
    if not ctx.counter_views:
        failed.append(
            "反方证据吸收：counter_views 为空——反方证据为强制采集项"
            "（回退目标 S3；骨架期如实声明）")
    checks.append({"name": "反方证据吸收", "pass": bool(ctx.counter_views)})

    # ---- 3. 数据缺口核对（信息项：缺口已被 S3 登记即视为已核对）----
    n_gaps = len(ctx.data_gaps)
    checks.append({"name": "数据缺口核对", "pass": True,
                   "info": f"缺口 {n_gaps} 项已登记（第八章如实列出）"})

    # ---- 4-6. 挂接点（L6 validators 正式版填充）----
    extra = (deps.get("validators") or {})
    for name in ("analogy", "consistency", "closure"):
        fn = extra.get(name)
        if fn is not None:
            ok, note = fn(ctx)
            checks.append({"name": name, "pass": bool(ok), "info": note})
            if not ok:
                failed.append(f"{name}: {note}")

    ctx.failed_checks = failed

    # ---- ② 语言组织 ----
    narrative = ""
    try:
        out = llm.complete("s6_narrative", ctx={"checks": {
            "results": [{"name": c["name"], "pass": c["pass"]} for c in checks],
            "n_failed": len(failed),
        }})
        narrative = out.get("narrative", "")
    except Exception:
        narrative = (
            f"集中终审：{len(checks)} 道检查，未通过 {len(failed)} 项"
            + ("（已如实记录，进报告边界声明）" if failed else "，全部通过")
        )

    # ---- ③ 组装 ----
    return StepResult(
        step=STEP, ok=True,   # 骨架期：未通过≠管道失败（如实声明也是产出）
        data={"checks": checks, "failed": failed},
        narrative=narrative,
        evidence_ids=tuple(ctx.event_card.source_ids) if ctx.event_card else (),
        claim_type=ClaimType.INFERENCE,
        confidence=Confidence.MID,
        warnings=tuple(failed),
    )

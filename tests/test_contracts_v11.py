# -*- coding: utf-8 -*-
"""tests/test_contracts_v11.py — L0 v1.1 修复回归测试（2026-09-15）

验证内容：
  A. 审查报告全部修复项的新拒绝路径（v1.1 新校验确实生效）
  B. 合法数据不受影响（v1 全部合法构造仍然通过 + JSON roundtrip）
  C. Field(pattern=) 声明进入导出 JSON Schema（D3 修复物证）

运行：venv/Scripts/python.exe tests/test_contracts_v11.py（exit 0 = 全过）
包位置：项目/L0/（2026-09-15 由 contracts/ 更名，import 名 L0）
"""
import sys
import json
import os
from datetime import date, datetime

# 相对路径推导（可移植：任何用户名/任何盘符下，只要目录结构不变即可运行）
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "项目"))

from pydantic import ValidationError

from L0 import (
    Chapter, Report, ReportBundle, EventCard, EventNumber, Claim, CounterView,
    Evidence, EvidenceRequest, DataGap, ShockVector, UnquantifiablePart,
    ConductionPath, FeedbackLoop, FirmImpact, ConductionMatrix,
    QuantResult, ParamUsage, Baseline, CHAPTER_TITLES,
)

results = []


def chk(name, fn):
    try:
        fn()
        results.append(("PASS", name))
    except Exception as e:
        results.append(("FAIL", f"{name}: {type(e).__name__}: {str(e)[:150]}"))


def reject(name, fn):
    """断言 fn 抛 ValidationError（新拒绝路径生效）"""
    try:
        fn()
        results.append(("FAIL", f"{name}: 未被拒绝（预期 ValidationError）"))
    except ValidationError:
        results.append(("PASS", name))
    except Exception as e:
        results.append(("FAIL", f"{name}: 异常类型错误 {type(e).__name__}: {str(e)[:100]}"))


def accept(name, fn):
    """断言 fn 正常返回（合法数据不受影响）"""
    try:
        fn()
        results.append(("PASS", name))
    except Exception as e:
        results.append(("FAIL", f"{name}: 合法数据被误拒 {type(e).__name__}: {str(e)[:150]}"))


# ---------- 公共合法构造 ----------
def mk_evidence(eid="E001"):
    return Evidence(id=eid, source_type="A", source_title="公告", locator="f.pdf#37",
                    as_of=date(2026, 7, 15), caliber="营业成本口径", quote="原文",
                    url_or_path=None, retrieved_at=datetime(2026, 9, 15, 10, 0))


def mk_event(ev_id="EV001", source_ids=None):
    return EventCard(id=ev_id, title="能耗新规", event_type="政策发布", description="d",
                     occurred_at=date(2026, 8, 1), announced_at=date(2026, 7, 15),
                     domain="pv", scope="全国", certainty="enforced", reversibility="low",
                     source_ids=source_ids if source_ids is not None else ["E001"])


def mk_shock(sh_id="SH001", **kw):
    base = dict(id=sh_id, event_id="EV001", shock_type="cost", target_segment="seg_polysilicon",
                direction=-1, magnitude_low=5.0, magnitude_high=10.0, magnitude_unit="%",
                caliber="not_applicable", confidence="mid", transform_chain=["约束→行为→成本"],
                transform_path="constraint_chain", evidence_ids=["E001"])
    base.update(kw)
    return ShockVector(**base)


def mk_param():
    return ParamUsage(param_key="edge:a.b.cost_share", value=0.3, status="calibrated",
                      evidence_ids=["E001"], as_of=date(2026, 7, 1))


def mk_baseline():
    return Baseline(description="无冲击", construction="历史均值", value=0.0,
                    value_unit="pp", evidence_ids=["E001"])


def mk_quant(qid="Q001", **kw):
    base = dict(id=qid, target="seg_wafer", metric="毛利率变动", method="sensitivity",
                formula="Δ毛利率=-cs×Δp×(1-pt)", params_used=[mk_param()],
                result_low=-4.0, result_high=-2.0, result_unit="pp", baseline=mk_baseline(),
                horizon="short", limitations=["参数为行业均值"], evidence_ids=["E001"])
    base.update(kw)
    return QuantResult(**base)


def mk_path(cp_id="CP001", **kw):
    base = dict(id=cp_id, shock_id="SH001", path=["seg_polysilicon", "seg_wafer"],
                direction="cost_push", horizon="short", level="segment", sign="negative",
                intensity="high", intensity_basis="议价力判据", is_blocked=False,
                block_reason=None, evidence_ids=["E001"], claim_id=None)
    base.update(kw)
    return ConductionPath(**base)


def mk_loop(fb_id="FB001", **kw):
    base = dict(id=fb_id, loop_type="demand_backlash",
                path=["seg_wafer", "seg_station", "seg_wafer"],
                trigger_condition="组件价格涨幅超阈值", time_lag="short", strength="mid",
                self_dissolving=False, evidence_ids=["E001"])
    base.update(kw)
    return FeedbackLoop(**base)


def mk_report(event_id="EV001"):
    cl = Claim(id="CL001", text="结论", claim_type="fact", evidence_ids=["E001"], step="S7")
    chs = [Chapter(no=i, title=CHAPTER_TITLES[i], claims=[cl]) for i in range(1, 9)]
    return Report(event_id=event_id, title="T", overall_conclusion="C（置信度：中）",
                  chapters=chs, generated_at=datetime(2026, 9, 15, 19, 0))


def mk_bundle(report=None, evidences=None):
    return ReportBundle(report=report or mk_report(), event_card=mk_event(),
                        shock_vectors=[mk_shock()], evidences=evidences or [mk_evidence()],
                        conduction=[], quant_results=[], failed_checks=[],
                        trace_file="runs/demo/trace.jsonl")


# ========== A. v1.1 修复项：新拒绝路径 ==========

# A1: NaN/Inf
reject("A1: ShockVector magnitude_low=NaN 被拒", lambda: mk_shock(magnitude_low=float("nan")))
reject("A1: ShockVector magnitude_high=inf 被拒", lambda: mk_shock(magnitude_high=float("inf")))
reject("A1: QuantResult result_low=NaN 被拒", lambda: mk_quant(result_low=float("nan")))
reject("A1: QuantResult result_high=inf 被拒", lambda: mk_quant(result_high=float("inf")))
reject("A1: ParamUsage.value=NaN 被拒",
       lambda: ParamUsage(param_key="k", value=float("nan"), status="prior_uncalibrated",
                          evidence_ids=["E001"], as_of=date(2026, 7, 1)))
reject("A1: Baseline.value=NaN 被拒",
       lambda: Baseline(description="d", construction="均值", value=float("nan"),
                        value_unit="pp", evidence_ids=["E001"]))
reject("A1: EventNumber.value=NaN 被拒",
       lambda: EventNumber(label="l", value=float("nan"), unit="%", caliber="na", evidence_id="E001"))
reject("A1: FirmImpact financial_endurance=NaN 被拒",
       lambda: FirmImpact(firm_id="f", firm_name="F", exposure_segment=["seg_wafer"],
                          net_sign="negative", tier="受损", financial_endurance=float("nan"),
                          evidence_ids=["E001"]))

# B1: loops 重复 id
def loops_dup():
    ConductionMatrix(shock_id="SH001", paths=[mk_path()],
                     loops=[mk_loop("FB001"), mk_loop("FB001", loop_type="supply_backlash")],
                     block_points=[])
reject("B1: loops 重复 FB-id 被拒（死代码修复）", loops_dup)

# A2: block_points 与 is_blocked 不一致
def block_mismatch():
    ConductionMatrix(shock_id="SH001", paths=[mk_path(is_blocked=True, block_reason="无法转嫁")],
                     loops=[], block_points=[])
reject("A2: is_blocked=True 但 block_points 空 被拒", block_mismatch)


def block_mismatch2():
    ConductionMatrix(shock_id="SH001", paths=[mk_path()],
                     loops=[], block_points=["CP001"])
reject("A2: block_points 引用 is_blocked=False 路径 被拒", block_mismatch2)

# B2: FeedbackLoop 不闭合
reject("B2: FeedbackLoop path 不闭合被拒",
       lambda: mk_loop(path=["seg_wafer", "seg_station", "seg_module"]))

# C1: source_ids 空
reject("C1: EventCard source_ids=[] 被拒", lambda: mk_event(source_ids=[]))

# C5: Unicode 数字 id
reject("C5: 全角数字 id 'E０１' 被拒", lambda: mk_evidence("E０１"))
reject("C5: 阿拉伯-印度数字 id 被拒",
       lambda: mk_evidence("E٠٠١"))

# D3: evidences 重复
def ev_dup():
    mk_bundle(evidences=[mk_evidence("E001"), mk_evidence("E001")])
reject("D3: evidences 内 E-id 重复被拒", ev_dup)


def ev_missing_ref():
    cl = Claim(id="CL001", text="x", claim_type="fact", evidence_ids=["E999"], step="S7")
    chs = [Chapter(no=i, title=CHAPTER_TITLES[i], claims=[cl]) for i in range(1, 9)]
    r = Report(event_id="EV001", title="T", overall_conclusion="C",
               chapters=chs, generated_at=datetime(2026, 9, 15, 19, 0))
    ReportBundle(report=r, event_card=mk_event(), shock_vectors=[],
                 evidences=[mk_evidence("E001")], conduction=[], quant_results=[],
                 failed_checks=[], trace_file="t.jsonl")
reject("D3: Claim 引用不在 evidences 清单中的 E-id 被拒", ev_missing_ref)

# ========== B. 合法数据回归（v1 全部合法构造不受影响） ==========

accept("B: Evidence 合法构造", lambda: mk_evidence())
accept("B: EvidenceRequest 合法+filled_by",
       lambda: EvidenceRequest(id="ER001", what="成本占比", why="S5 校准",
                               min_level="B", filled_by=["E001", "E002"]))
accept("B: DataGap 合法", lambda: DataGap(id="GAP001", request_id="ER001",
                                          impact="S5 拒绝计算", workaround=None))
accept("B: Claim/CounterView 合法",
       lambda: CounterView(claim_id="CL001", view="v", evidence_ids=["E001"],
                           disposition="open"))
accept("B: EventCard 合法（含时间序）", lambda: mk_event())
accept("B: EventCard announced==occurred 合法",
       lambda: mk_event() if (mk_event().announced_at, mk_event().occurred_at) else None)
accept("B: ShockVector 合法（约定乙：幅度带符号）",
       lambda: mk_shock(direction=-1, magnitude_low=5.0, magnitude_high=10.0))
accept("B: ShockVector 单点估计 low=high", lambda: mk_shock(magnitude_low=7.0, magnitude_high=7.0))
accept("B: QuantResult 负值区间 -4~-2 合法", lambda: mk_quant())
accept("B: Baseline 定性对照 value/unit 都空",
       lambda: Baseline(description="d", construction="类比", value=None,
                        value_unit=None, evidence_ids=["E001"]))
accept("B: ConductionPath 合法", lambda: mk_path())
accept("B: ConductionPath is_blocked=True+reason 合法",
       lambda: mk_path(is_blocked=True, block_reason="低价环节无法转嫁"))
accept("B: FeedbackLoop 闭合环合法", lambda: mk_loop())
accept("B: FirmImpact 合法（tier 开放词表保留）",
       lambda: FirmImpact(firm_id="f", firm_name="F", exposure_segment=["seg_wafer"],
                          net_sign="negative", tier="受损", evidence_ids=["E001"]))
accept("B: ConductionMatrix block_points 全量一致合法",
       lambda: ConductionMatrix(shock_id="SH001",
                                paths=[mk_path(), mk_path("CP002", is_blocked=True,
                                                          block_reason="无法转嫁")],
                                loops=[mk_loop()], block_points=["CP002"]))
accept("B: Report 八章合法", lambda: mk_report())
accept("B: ReportBundle 合法+引用闭包", lambda: mk_bundle())

# JSON roundtrip（全部主结构）
accept("B: 全链 model_dump_json/model_validate roundtrip", lambda: (
    ReportBundle.model_validate(json.loads(mk_bundle().model_dump_json())),
    QuantResult.model_validate(json.loads(mk_quant().model_dump_json())),
    ShockVector.model_validate(json.loads(mk_shock().model_dump_json())),
    EventCard.model_validate(json.loads(mk_event().model_dump_json()))))


# ========== C. Schema pattern 物证（D3 修复） ==========
def schema_has_pattern():
    import L0.report as cr
    s = cr.Report.model_json_schema()
    assert s["properties"]["event_id"].get("pattern") == r"EV[0-9]+", \
        f"Report.event_id pattern 未进 schema: {s['properties']['event_id']}"
    import L0.shock as cs
    s2 = cs.ShockVector.model_json_schema()
    assert s2["properties"]["id"].get("pattern") == r"SH[0-9]+"
    assert s2["properties"]["event_id"].get("pattern") == r"EV[0-9]+"
chk("检查C项: Field(pattern) 进入 JSON Schema（Report/ShockVector）", schema_has_pattern)


# ========== 汇总 ==========
fails = [n for s, n in results if s == "FAIL"]
for s, n in results:
    print(s, n)
print(f"TOTAL: {len(results)}  FAIL: {len(fails)}")
sys.exit(1 if fails else 0)

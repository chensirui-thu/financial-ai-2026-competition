# -*- coding: utf-8 -*-
"""tests/test_l6_final_check.py — L6 校验层行为测试

覆盖：
  assertions     S0/S3/S5 出口断言 + 报告审计（三标纪律/反方/缺口声明/
                 C 级独撑拦截 + 快照引用闭包）
  六道终审       逻辑闭环（全利好拦截）/ 反方吸收（零反方/全 open）/
                 口径一致性（生造口径拦截）/ 参数完备（拒绝记录非空）/
                 类比一致性 / 数据自洽
  L5 集成        as_validator_deps 挂进 s6_validate → 空管道全链跑通，
                 L6 判据结果进 ctx.failed_checks

运行：venv\\Scripts\\python tests\\test_l6_final_check.py（exit 0 = 全过）
"""
import os
import sys
from datetime import date, datetime

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "项目"))

from L0.enums import (
    Certainty, ClaimType, Confidence, Direction, EvidenceLevel,
    Horizon, ImpactSign, Intensity, ParamStatus, QuantMethod,
    Reversibility, ShockType, AnalysisLevel,
)
from L0.claim import Claim, CounterView
from L0.evidence import DataGap, Evidence, EvidenceRequest
from L0.event import EventCard, EventNumber
from L0.quant import Baseline, ParamUsage, QuantResult
from L0.conduction import ConductionPath
from L6 import assertions, s6_final_check

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PV_L1 = os.path.join(ROOT, "项目", "L1")

results = []


def chk(name, fn):
    try:
        fn()
        results.append(("PASS", name))
    except Exception as e:
        results.append(("FAIL", f"{name}: {type(e).__name__}: {str(e)[:200]}"))


class Ctx:  # 轻量 Context 替身（六道判据只读属性）
    def __init__(self, **kw):
        self.quant_results = []
        self.quant_refusals = []
        self.evidences = []
        self.data_gaps = []
        self.counter_views = []
        self.conduction_paths = []
        self.feedback_loops = []
        self.report = None
        for k, v in kw.items():
            setattr(self, k, v)


def make_event():
    return EventCard(
        id="EV001", title="t", event_type="政策发布", description="d",
        occurred_at=date(2026, 7, 1), announced_at=date(2026, 6, 25),
        domain="pv", scope="全国", certainty=Certainty.ENFORCED,
        reversibility=Reversibility.MID, source_ids=["E001"])


def make_qr(qid="Q001", method=QuantMethod.SENSITIVITY, status=ParamStatus.CALIBRATED,
            ev=("E001",), result=(-2.0, -1.0)):
    return QuantResult(
        id=qid, target="seg_b", metric="毛利率", method=method,
        formula="f",
        params_used=[ParamUsage(
            param_key="edge:a->b.cost_share", value=0.4, status=status,
            evidence_ids=list(ev), as_of=date(2026, 6, 30))],
        result_low=result[0], result_high=result[1], result_unit="pp",
        baseline=Baseline(description="b", construction="c",
                          value=None, value_unit=None, evidence_ids=list(ev)),
        horizon=Horizon.SHORT, limitations=("l1",), evidence_ids=list(ev))


# ======================================================================
# assertions
# ======================================================================

def t_assert_event():
    ok = assertions.assert_event_card(make_event())
    assert ok == []
    bad = assertions.assert_event_card(None)
    assert bad and "缺失" in bad[0]
    card = make_event()
    object.__setattr__(card, "source_ids", [])
    bad2 = assertions.assert_event_card(card)
    assert any("零证据" in x for x in bad2)


def t_assert_evidence():
    assert assertions.assert_evidences_nonempty([], 0) == []
    v = assertions.assert_evidences_nonempty([], 3)
    assert v and "零命中" in v[0]


def t_assert_quant_guarded():
    v = assertions.assert_quant_guarded([], [])
    assert v and "空转" in v[0]
    # 无值（uncalibrated）参数进测算 = 违规（入口拦截被绕过）
    qr = make_qr(status=ParamStatus.UNCALIBRATED)
    v2 = assertions.assert_quant_guarded([qr], [])
    assert any("无值参数" in x or "非 calibrated" in x for x in v2), v2
    # calibrated 与 prior_uncalibrated（有值）均合法（2026-09-25：标记不拦路）
    assert assertions.assert_quant_guarded([make_qr()], []) == []
    qr2 = make_qr(status=ParamStatus.PRIOR_UNCALIBRATED)
    assert assertions.assert_quant_guarded([qr2], []) == [], \
        "prior_uncalibrated 有值应放行（标记不拦路）"


def t_audit_report_tri_label():
    from L0.report import Report, Chapter, CHAPTER_TITLES
    chs = [Chapter(no=i, title=CHAPTER_TITLES[i], claims=[]) for i in range(1, 9)]
    # 1) fact 无证据
    chs[0].claims.append(Claim(id="CL001", text="t", claim_type=ClaimType.FACT,
                               evidence_ids=[], step="S0"))
    # 2) inference 无方法无证据
    chs[1].claims.append(Claim(id="CL002", text="t", claim_type=ClaimType.INFERENCE,
                               evidence_ids=[], step="S4"))
    # 3) 第六章空反方
    # 4) 第八章无缺口声明
    report = Report(event_id="EV001", title="t", overall_conclusion="c",
                    chapters=chs, generated_at=datetime(2026, 9, 18, 12, 0))
    v = assertions.audit_report(report)
    joined = "\n".join(v)
    assert "fact 类陈述无证据" in joined
    assert "退化为拍脑袋" in joined
    assert "反方观点为空" in joined
    assert "未显式声明" in joined


# ======================================================================
# 六道终审
# ======================================================================

def t_logic_closure():
    # 全利好无反馈环 → 拦截
    pos = ConductionPath(
        id="CP001", shock_id="SH001", path=["a", "b"],
        direction=Direction.COST_PUSH, horizon=Horizon.SHORT,
        level=AnalysisLevel.SEGMENT, sign=ImpactSign.POSITIVE,
        intensity=Intensity.MID, intensity_basis="x", is_blocked=False,
        block_reason=None, evidence_ids=["E001"])
    ctx = Ctx(conduction_paths=[pos], feedback_loops=[])
    ok, note = s6_final_check.check_logic_closure(ctx)
    assert not ok and "全链条共赢" in note
    # 有受损环节 → 过
    neg = ConductionPath(
        id="CP002", shock_id="SH001", path=["a", "c"],
        direction=Direction.COST_PUSH, horizon=Horizon.SHORT,
        level=AnalysisLevel.SEGMENT, sign=ImpactSign.NEGATIVE,
        intensity=Intensity.MID, intensity_basis="x", is_blocked=False,
        block_reason=None, evidence_ids=["E001"])
    ctx2 = Ctx(conduction_paths=[pos, neg], feedback_loops=[])
    ok2, _ = s6_final_check.check_logic_closure(ctx2)
    assert ok2


def t_counter_absorption():
    ok, note = s6_final_check.check_counter_absorption(Ctx())
    assert not ok and "强制采集" in note
    cv_open = CounterView(claim_id="CL001", view="v", evidence_ids=["E001"],
                          disposition="open")
    ctx = Ctx(counter_views=[cv_open])
    ok2, note2 = s6_final_check.check_counter_absorption(ctx)
    assert not ok2 and "未吸收" in note2
    cv_abs = CounterView(claim_id="CL001", view="v", evidence_ids=["E001"],
                         disposition="absorbed")
    ctx2 = Ctx(counter_views=[cv_abs, cv_open])
    ok3, note3 = s6_final_check.check_counter_absorption(ctx2)
    assert ok3 and "已吸收" in note3


def t_caliber_consistency():
    qr = make_qr()
    key = "edge:a->b.cost_share"
    ok, _ = s6_final_check.check_caliber_consistency(
        Ctx(quant_results=[qr]), l1_root=PV_L1,
        param_calibers={key: "营业成本口径"})
    assert ok
    ok2, note = s6_final_check.check_caliber_consistency(
        Ctx(quant_results=[qr]), l1_root=PV_L1,
        param_calibers={key: "自造口径X"})
    assert not ok2 and "无法解析" in note
    # 无映射 → 降级恒过（不误伤）
    ok3, note3 = s6_final_check.check_caliber_consistency(
        Ctx(quant_results=[qr]), l1_root=PV_L1, param_calibers=None)
    assert ok3 and "降级" in note3


def t_param_completeness():
    ok, _ = s6_final_check.check_param_completeness(Ctx())
    assert ok
    # 参数类拒绝（无值/值域越界）→ 未通过
    ctx = Ctx(quant_refusals=[{"kind": "参数无值", "reason": "未校准"}])
    ok2, note = s6_final_check.check_param_completeness(ctx)
    assert not ok2 and "拒绝记录" in note
    # 类型未接线（模型能力边界）→ 参数完备视为通过（2026-09-28 口径）
    ctx2 = Ctx(quant_refusals=[{"kind": "类型未接线", "reason": "量→价未接"}])
    ok3, note3 = s6_final_check.check_param_completeness(ctx2)
    assert ok3 and "类型未接线" in note3, note3


def t_analogy_consistency():
    ok, note = s6_final_check.check_analogy_consistency(Ctx())
    assert ok and "未使用历史类比" in note
    # 类比结果为正、主结论利空、limitations 无差异声明 → 拦
    qr = make_qr(method=QuantMethod.ANALOGY, result=(1.0, 2.0))

    class R:
        overall_conclusion = "整体利空承压"

    ctx = Ctx(quant_results=[qr], report=R())
    ok2, note2 = s6_final_check.check_analogy_consistency(ctx)
    assert not ok2 and "矛盾" in note2


def t_data_consistency():
    e1 = Evidence(id="E001", source_type=EvidenceLevel.B, source_title="同源",
                  locator="a.pdf#1", as_of=date(2026, 6, 30),
                  caliber="营业成本口径", quote="占比38.2%",
                  retrieved_at=datetime(2026, 9, 18, 12, 0))
    e2 = Evidence(id="E002", source_type=EvidenceLevel.B, source_title="同源",
                  locator="a.pdf#2", as_of=date(2026, 6, 30),
                  caliber="营业成本口径", quote="占比36.1%",
                  retrieved_at=datetime(2026, 9, 18, 12, 0))
    ctx = Ctx(evidences=[e1, e2], data_gaps=[])
    ok, note = s6_final_check.check_data_consistency(ctx)
    assert not ok and "冲突" in note
    # 有缺口声明（并列展示的载体）→ 通过
    gap = DataGap(id="GAP001", request_id="ER001", impact="数据冲突并列展示",
                  workaround=None)
    ok2, _ = s6_final_check.check_data_consistency(
        Ctx(evidences=[e1, e2], data_gaps=[gap]))
    assert ok2


# ======================================================================
# L5 集成：六道终审挂进 s6_validate 跑空管道
# ======================================================================

def t_integration_with_l5():
    from L4.client import MockLLMClient
    from L5.base import Context, Pipeline
    from L5.prompts_builtin import build_builtin_registry
    from L5 import (s0_event_parse, s1_shock_quantify, s2_chain_locate,
                    s3_evidence, s4_conduction, s5_quantify, s6_validate,
                    s7_report)
    import tempfile

    class MC:
        def lookup(self, what):
            return {"source_type": "B", "source_title": "s", "locator": "x#1",
                    "as_of": date(2026, 6, 30), "caliber": "营业成本口径"}

    steps = [("S0", s0_event_parse.run), ("S1", s1_shock_quantify.run),
             ("S2", s2_chain_locate.run), ("S3", s3_evidence.run),
             ("S4", s4_conduction.run), ("S5", s5_quantify.run),
             ("S6", s6_validate.run), ("S7", s7_report.run)]
    tmp = tempfile.mkdtemp(prefix="l6_int_")
    card = make_event()
    deps = {
        "l1_root": PV_L1, "event_card": card,
        "target_segment": "seg_polysilicon",
        "terminus_segment": "seg_station", "corpus": MC(),
        "generated_at": datetime(2026, 9, 18, 12, 0),
        "trace_path": os.path.join(tmp, "trace.jsonl"),
        # 六道终审挂接（L6 → L5 的对接点）
        "validators": s6_final_check.as_validator_deps(PV_L1),
    }
    pipe = Pipeline(steps, now=datetime(2026, 9, 18, 12, 0))
    ctx = Context(domain="pv")
    ctx, failed = pipe.run(ctx, MockLLMClient(build_builtin_registry()), deps)
    assert failed is None
    joined = "\n".join(ctx.failed_checks)
    # 参数完备（2026-09-28 口径）：只有"参数类"拒绝（无值/值域越界）
    # 才判参数不完备；"类型未接线"归独立检查项；"其他"（缺向量降级）
    # 不计入本项。断言与实际拒绝类型一致。
    _param_bad = any(
        r.get("kind") in ("参数无值", "值域越界")
        for r in ctx.quant_refusals if isinstance(r, dict))
    if _param_bad:
        assert "参数校准完备" in joined, joined
    _unwired = any(
        r.get("kind") == "类型未接线"
        for r in ctx.quant_refusals if isinstance(r, dict))
    if _unwired:
        assert "冲击类型接线完备" in joined, joined
    # 反方吸收（2026-09-26 起 S3 强制采集反方证据）：
    # 采到 → 该项通过（不在 failed_checks）；未采到 → 如实记录未通过。
    # 断言"两者之一成立"（不再假设必然失败）
    if not ctx.counter_views:
        assert "反方" in joined, joined
    assert ctx.report_bundle is not None


chk("assert: S0 事件卡断言", t_assert_event)
chk("assert: S3 零命中断言", t_assert_evidence)
chk("assert: S5 空转/非校准快照", t_assert_quant_guarded)
chk("audit: 三标纪律+反方+缺口", t_audit_report_tri_label)
chk("终审: 逻辑闭环（全利好拦截）", t_logic_closure)
chk("终审: 反方吸收三态", t_counter_absorption)
chk("终审: 口径执法（生造口径拦）", t_caliber_consistency)
chk("终审: 参数完备（拒绝记录）", t_param_completeness)
chk("终审: 类比一致性", t_analogy_consistency)
chk("终审: 数据自洽（冲突需声明）", t_data_consistency)
chk("集成: L6 挂进 L5 s6 空管道跑通", t_integration_with_l5)

fails = [n for s, n in results if s == "FAIL"]
for s, n in results:
    print(s, n)
print(f"TOTAL: {len(results)}  FAIL: {len(fails)}")
sys.exit(1 if fails else 0)

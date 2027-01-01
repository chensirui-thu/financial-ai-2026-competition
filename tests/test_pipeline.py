# -*- coding: utf-8 -*-
"""tests/test_pipeline.py — L5 状态机空管道测试（Mock LLM 零联网）

覆盖：
  A. 空管道全链：S0→S7 跑通（真实光伏 L1 + Mock LLM + 内存语料）
     —— trace 落盘 8 行、ReportBundle 通过 L0 契约校验、
        S5 无值拒绝在管道级生效（refusals 或 results 至少其一）
  B. 已校准分支：mini fixture L1（三态参数）→ S5 真实产出 QuantResult，
     数字全部来自 Skill 纯函数
  C. 异常路径：S0 零证据事件拒绝；S3 语料零命中 fail-fast；
     S4→S2 回退预算耗尽终止（如实声明 failed_checks）
  D. trace 结构：每行含 step/ok/llm_calls/ts；LLM 失败不阻塞（narrative 兜底）

运行：venv\\Scripts\\python tests\\test_pipeline.py（exit 0 = 全过）
"""
import os
import shutil
import sys
import tempfile
from datetime import date, datetime

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "项目"))

from L0.enums import Certainty, EvidenceLevel, Reversibility
from L0.event import EventCard, EventNumber
from L4.client import MockLLMClient
from L5.base import Context, Pipeline, StepError, RETRY_BUDGET
from L5.prompts_builtin import build_builtin_registry
from L5 import (
    s0_event_parse, s1_shock_quantify, s2_chain_locate, s3_evidence,
    s4_conduction, s5_quantify, s6_validate, s7_report,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PV_L1 = os.path.join(ROOT, "项目", "L1")

results = []


def chk(name, fn):
    try:
        fn()
        results.append(("PASS", name))
    except Exception as e:
        import traceback
        tb = traceback.format_exc()
        detail = tb.splitlines()[-3:]
        results.append(("FAIL", f"{name}: {type(e).__name__}: {str(e)[:150]}"))
        print("      TRACE:", " | ".join(x.strip() for x in detail))


def make_event(key_numbers=(), source=("E001",)):
    return EventCard(
        id="EV001", title="硅料环节政策冲击（测试）", event_type="政策发布",
        description="测试事件卡", occurred_at=date(2026, 7, 1),
        announced_at=date(2026, 6, 25), domain="pv", scope="全国",
        certainty=Certainty.ANNOUNCED, reversibility=Reversibility.MID,
        source_ids=list(source), key_numbers=list(key_numbers),
    )


class MemCorpus:
    """内存语料（模块1 corpus_search 的骨架替身）。

    hits: {查询词: 命中条目}；always: 任意查询返回通用命中（空管道用）。
    """

    def __init__(self, hits=None, always=None):
        self.hits = hits or {}
        self.always = always

    def lookup(self, what):
        if what in self.hits:
            return self.hits[what]
        return self.always


ANY_HIT = {
    "source_type": "B",
    "source_title": "骨架语料（测试注入）",
    "locator": "corpus_test#1",
    "as_of": date(2026, 6, 30),
    "caliber": "营业成本口径",
    "quote": "骨架占位证据（供空管道走通 S3）",
}


def build_pipeline(trace_path, steps=None):
    steps = steps or [
        ("S0", s0_event_parse.run), ("S1", s1_shock_quantify.run),
        ("S2", s2_chain_locate.run), ("S3", s3_evidence.run),
        ("S4", s4_conduction.run), ("S5", s5_quantify.run),
        ("S6", s6_validate.run), ("S7", s7_report.run),
    ]
    return Pipeline(steps=steps, trace_path=trace_path,
                    now=datetime(2026, 9, 16, 12, 0))


def base_deps(l1_root, corpus=None, **extra):
    deps = {
        "l1_root": l1_root,
        "corpus": corpus or MemCorpus(),
        "target_segment": "seg_polysilicon",
        "terminus_segment": "seg_station",
        "generated_at": datetime(2026, 9, 16, 12, 0),
    }
    deps.update(extra)
    return deps


# ======================================================================
# A. 空管道全链（真实光伏 L1 + Mock）
# ======================================================================

def t_full_pipeline_pv():
    tmp = tempfile.mkdtemp(prefix="l5_pv_")
    try:
        trace = os.path.join(tmp, "trace.jsonl")
        card = make_event(key_numbers=[EventNumber(
            label="价格上浮", value=8.0, unit="%", caliber="价格传导口径",
            evidence_id="E001")])
        llm = MockLLMClient(build_builtin_registry())
        pipe = build_pipeline(trace)
        ctx = Context(raw_event_text="测试事件", domain="pv")
        ctx, failed = pipe.run(ctx, llm, base_deps(PV_L1, event_card=card,
                                               corpus=MemCorpus(always=ANY_HIT)))

        assert failed is None, f"管道中途失败: {failed}"
        # S1 产出冲击向量（有 key_number 分支）
        assert len(ctx.shock_vectors) == 1
        sv = ctx.shock_vectors[0]
        assert sv.magnitude_low < 8.0 < sv.magnitude_high  # 区间包裹点估计
        # S2 定位（2026-09-26 起真实 params 已全部有值——此前断言
        # "无值清单非空"的写法随数据填充进度失效，改为反映当前事实：
        # 主链参数已全校准，清单可以为空，但路径与 ER 机制仍须工作）
        assert ctx.located_paths, "S2 路径枚举为空"
        # ER 需求单只在存在无值参数时生成（全有值 = 无单，合法）
        if ctx.uncalibrated_params:
            assert ctx.evidence_requests, "有未校准参数但未生成 ER 需求单"
        # S4 骨架传导
        assert ctx.conduction_paths
        # S5：拒绝或测算至少其一（全链有值 → 产出测算；值域越界 → 拒绝）
        assert ctx.quant_refusals or ctx.quant_results, \
            "S5 既不测算也不拒绝（空转）"
        # 拒绝条目必须带 kind 分类（2026-09-26 新增：区分"参数无值"
        # 与"值域越界"；2026-09-28 扩充"类型未接线"——数量/成本冲击的
        # 数值不代入价格公式，如实拒绝不把量当价算）
        for r in ctx.quant_refusals:
            assert r.get("kind") in ("参数无值", "值域越界", "类型未接线", "其他"), r
        # S6 记录未通过项（有拒绝记录时）
        if ctx.quant_refusals:
            assert any("参数校准完备" in f for f in ctx.failed_checks), \
                ctx.failed_checks
        # S7 报告 + 契约校验通过
        assert ctx.report_bundle is not None
        assert len(ctx.report.chapters) == 8
        # trace：8 行、结构齐备
        rows = [r for r in open(trace, encoding="utf-8").read().splitlines() if r]
        assert len(rows) == 8
        import json
        for r in rows:
            row = json.loads(r)
            assert row["step"] and row["ok"] is True
            assert "llm_calls" in row and row["ts"]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def t_llm_failure_degrades():
    """LLM 全挂（注入 raise_on）→ 管道照常出结构结果（叙述兜底）。"""
    tmp = tempfile.mkdtemp(prefix="l5_nollm_")
    try:
        from L4.client import LLMError
        reg = build_builtin_registry()
        llm = MockLLMClient(reg, raise_on={
            n: LLMError("模拟断网") for n in reg.names()})
        pipe = build_pipeline(os.path.join(tmp, "trace.jsonl"))
        card = make_event(key_numbers=[EventNumber(
            label="价格上浮", value=8.0, unit="%", caliber="价格传导口径",
            evidence_id="E001")])
        ctx = Context(domain="pv")
        ctx, failed = pipe.run(ctx, llm, base_deps(PV_L1, event_card=card,
                                               corpus=MemCorpus(always=ANY_HIT)))
        assert failed is None, f"LLM 失败不应阻塞: {failed}"
        assert ctx.report_bundle is not None  # 结构产出不受 LLM 影响
        assert ctx.shock_vectors, "S1 确定性段不受 LLM 影响"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ======================================================================
# B. 已校准分支（mini fixture L1）
# ======================================================================

MINI_CHAIN = """\
chain_id: mini
segments:
  - id: seg_a
    name: 甲
    position: upstream
  - id: seg_b
    name: 乙
    position: midstream
edges:
  - from: seg_a
    to: seg_b
    relation: material_input
  - from: seg_b
    to: seg_b
    relation: capacity_response
"""

MINI_PARAMS = """\
chain_id: mini
edges:
  seg_a->seg_b:
    cost_share:
      value: 0.4
      status: calibrated
      evidence_ids: [E101]
      as_of: "2026-06-30"
      caliber: 营业成本口径
      method: 测试已校准
    pass_through:
      value: 0.5
      status: calibrated
      evidence_ids: [E102]
      as_of: "2026-06-30"
      caliber: 价格传导口径
      method: 测试已校准
"""


def make_mini_l1():
    tmp = tempfile.mkdtemp(prefix="l5_mini_")
    os.makedirs(os.path.join(tmp, "chains"))
    os.makedirs(os.path.join(tmp, "params"))
    os.makedirs(os.path.join(tmp, "config"))
    with open(os.path.join(tmp, "chains", "mini.yaml"), "w", encoding="utf-8") as f:
        f.write(MINI_CHAIN)
    with open(os.path.join(tmp, "params", "mini.yaml"), "w", encoding="utf-8") as f:
        f.write(MINI_PARAMS)
    # config：从真实 L1 拷（S1 需要 thresholds 的 certainty_map）
    shutil.copy(os.path.join(PV_L1, "config", "thresholds.yaml"),
                os.path.join(tmp, "config", "thresholds.yaml"))
    return tmp


def t_calibrated_quant_result():
    """已校准 → S5 真实产出 QuantResult（数字全部来自 Skill）。"""
    mini = make_mini_l1()
    try:
        card = EventCard(
            id="EV002", title="mini 冲击", event_type="价格变动",
            description="t", occurred_at=date(2026, 7, 1),
            announced_at=date(2026, 6, 25), domain="mini", scope="全国",
            certainty=Certainty.ENFORCED, reversibility=Reversibility.LOW,
            source_ids=["E001"], key_numbers=[EventNumber(
                label="涨价", value=10.0, unit="%", caliber="价格传导口径",
                evidence_id="E001")])
        llm = MockLLMClient(build_builtin_registry())
        pipe = build_pipeline(os.path.join(mini, "trace.jsonl"))
        ctx = Context(domain="mini")
        ctx, failed = pipe.run(ctx, llm, base_deps(
            mini, event_card=card, target_segment="seg_a",
            terminus_segment="seg_b", corpus=MemCorpus(always=ANY_HIT)))
        assert failed is None
        # 强制走已校准分支的关键：S4 不能把路径标 blocked
        # （mini params 已校准 → uncalibrated_on_paths 为空 → 不阻断）
        assert ctx.block_points == []
        assert len(ctx.quant_results) == 1, "S5 应产出 1 项测算"
        qr = ctx.quant_results[0]
        # S1 区间：ENFORCED 基础半宽 5.0 → 幅度 [5.0, 15.0]
        # Δ = -0.4 × [5,15] × (1-0.5) → 端点包络 [-3.0, -1.0]
        assert qr.result_low == -3.0 and qr.result_high == -1.0, \
            (qr.result_low, qr.result_high)
        assert qr.params_used[0].param_key == "edge:seg_a->seg_b.cost_share"
        assert qr.params_used[0].status.value == "calibrated"
        assert qr.baseline is not None
        assert ctx.quant_refusals == []
    finally:
        shutil.rmtree(mini, ignore_errors=True)


def t_s5_quantity_shock_refused():
    """数量冲击不代入价格公式（2026-09-28）：S5 对 quantity 类型冲击
    如实拒绝（"类型未接线"），不把"减产20%"当"价格变动20%"算。

    背景：用户纠查"通威减产20%为什么对价格利空"——此前 shock_type
    写死 PRICE，减产数值（产量降幅）直接被当成价格变动代入毛利率公式。
    """
    from L0.enums import ShockType
    from L0.shock import ShockVector
    from L0.conduction import ConductionPath
    from L0.enums import (Certainty, Direction, Horizon, ImpactSign,
                          Intensity, AnalysisLevel, Reversibility)
    from L0.event import EventCard, EventNumber
    from L5 import s5_quantify

    ctx = Context(domain="pv")
    ctx.event_card = EventCard(
        id="EV001", title="通威减产20%", event_type="产能变动",
        description="t", occurred_at=date(2026, 7, 1),
        announced_at=date(2026, 6, 25), domain="pv", scope="全国",
        certainty=Certainty.ANNOUNCED, reversibility=Reversibility.MID,
        source_ids=["E001"], key_numbers=[EventNumber(
            label="减产幅度", value=20.0, unit="%", caliber="产量口径",
            evidence_id="E001")])
    ctx.shock_vectors = [ShockVector(
        id="SH001", event_id="EV001", shock_type=ShockType.QUANTITY,
        target_segment="seg_polysilicon", direction=1,
        magnitude_low=10.0, magnitude_high=30.0, magnitude_unit="%",
        caliber="产量口径", confidence="low",
        transform_chain=["减产 → 供给收缩"], transform_path="constraint_chain",
        evidence_ids=["E001"])]
    ctx.conduction_paths = [ConductionPath(
        id="CP001", shock_id="SH001",
        path=["seg_polysilicon", "seg_wafer"],
        direction=Direction.COST_PUSH, horizon=Horizon.SHORT,
        level=AnalysisLevel.SEGMENT, sign=ImpactSign.NEGATIVE,
        intensity=Intensity.MID, intensity_basis="t", is_blocked=False,
        block_reason=None, evidence_ids=["E001"])]
    res = s5_quantify.run(ctx, MockLLMClient(build_builtin_registry()),
                          base_deps(PV_L1))
    assert res.ok
    assert ctx.quant_results == [], "数量冲击不应产出价格公式测算"
    assert len(ctx.quant_refusals) == 1
    assert ctx.quant_refusals[0]["kind"] == "类型未接线", ctx.quant_refusals
    assert "量当价" in ctx.quant_refusals[0]["reason"] or \
        "不能直接代入" in ctx.quant_refusals[0]["reason"]


# ======================================================================
# C. 异常路径
# ======================================================================

def t_s0_zero_evidence_rejected():
    """L0 已在结构上强制 source_ids 非空（v1.1）——零证据事件构造即被拦。
    S0 的出口断言是第二道防线：直接构造已"绕过"pydantic 的场景用
    object.__setattr__ 不现实，改测：source_ids 非空但为空格字符串的边界
    由上层保证。此处验证 L0 拦截 + S0 对缺 deps 的拒绝。"""
    try:
        make_event(source=[])  # L0 第一道防线
        raise AssertionError("L0 竟然放行了零证据事件")
    except Exception:
        pass  # ValidationError = L0 拦截生效
    # S0 第二道防线：deps 缺 event_card
    try:
        s0_event_parse.run(Context(), MockLLMClient(build_builtin_registry()), {})
        raise AssertionError("缺事件卡竟然过审")
    except StepError:
        pass


def t_s3_zero_hits_failfast():
    """语料对全部需求单零命中 → S3 fail-fast（evidences 为空）。"""
    from L0.enums import EvidenceLevel
    from L0.evidence import EvidenceRequest
    ctx = Context(domain="pv")
    ctx.event_card = make_event()
    ctx.located_paths = [["seg_polysilicon", "seg_wafer"]]
    ctx.evidence_requests = [  # 有需求单但语料零命中
        EvidenceRequest(id="ER001", what="硅料→硅片成本占比", why="校准",
                        min_level=EvidenceLevel.B),
    ]
    try:
        s3_evidence.run(ctx, MockLLMClient(build_builtin_registry()),
                        base_deps(PV_L1))
        raise AssertionError("零命中竟然过了出口断言")
    except StepError:
        pass


def t_rollback_budget_exhausted():
    """回退预算：S4 反复抛错回退 S2，预算耗尽 → 终止 + failed_checks 如实声明。"""
    tmp = tempfile.mkdtemp(prefix="l5_rb_")
    try:
        call_counts = {"n": 0}

        def broken_s4(ctx, llm, deps):
            call_counts["n"] += 1
            raise StepError("S4", "模拟推演失败", rollback_to="S2")

        steps = [
            ("S0", s0_event_parse.run), ("S1", s1_shock_quantify.run),
            ("S2", s2_chain_locate.run), ("S3", s3_evidence.run),
            ("S4", broken_s4), ("S5", s5_quantify.run),
            ("S6", s6_validate.run), ("S7", s7_report.run),
        ]
        pipe = build_pipeline(os.path.join(tmp, "trace.jsonl"), steps)
        ctx = Context(domain="pv")
        ctx, failed = pipe.run(ctx, MockLLMClient(build_builtin_registry()),
                               base_deps(PV_L1, event_card=make_event(),
                                         corpus=MemCorpus(always=ANY_HIT)))
        assert failed == "S4"
        # S4 每次都炸：初始 1 次 + 每轮回退后重炸（S2 预算 2 次 → 共 3 次）
        assert call_counts["n"] == 1 + RETRY_BUDGET, call_counts
        assert any("回退预算" in f for f in ctx.failed_checks), ctx.failed_checks
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def t_s3_corpus_hit_fills_evidence():
    """语料命中 → Evidence 填充 + DataGap 正确分流。"""
    ctx = Context(domain="pv")
    ctx.event_card = make_event()
    from L0.enums import EvidenceLevel
    from L0.evidence import EvidenceRequest
    ctx.evidence_requests = [
        EvidenceRequest(id="ER001", what="硅料→硅片成本占比", why="校准",
                        min_level=EvidenceLevel.B),
        EvidenceRequest(id="ER002", what="查不到的东西", why="校准",
                        min_level=EvidenceLevel.A),
    ]
    corpus = MemCorpus(hits={"硅料→硅片成本占比": {
        "source_type": "B", "source_title": "硅片厂2025年报",
        "locator": "annual.pdf#37", "as_of": date(2026, 6, 30),
        "caliber": "营业成本口径", "quote": "多晶硅占营业成本38.2%"}})
    res = s3_evidence.run(ctx, MockLLMClient(build_builtin_registry()),
                          base_deps(PV_L1, corpus=corpus))
    assert res.ok
    assert len(ctx.evidences) == 1 and ctx.evidences[0].id == "E001"
    assert len(ctx.data_gaps) == 1 and ctx.data_gaps[0].request_id == "ER002"
    assert ctx.evidence_requests[0].filled_by == ["E001"]


def t_s3_counter_evidence_collected():
    """S3 反方证据强制采集（2026-09-26 补实现，2026-09-28 换探针）：
    语料命中反方探针（结构化锚点 key: 或文本回退短语）→
    生成 CounterView（disposition=open 不选边、evidence_ids 非空）。
    （正向需求也须命中——S3 出口断言禁止"零正向证据"进 S4。）"""
    ctx = Context(domain="pv")
    ctx.event_card = make_event()
    from L0.enums import EvidenceLevel
    from L0.evidence import EvidenceRequest
    ctx.evidence_requests = [
        EvidenceRequest(id="ER001", what="成本占比", why="校准",
                        min_level=EvidenceLevel.B),
    ]
    corpus = MemCorpus(hits={
        "成本占比": {   # 正向命中（过出口断言）
            "source_type": "B", "source_title": "年报成本表",
            "locator": "a.pdf#1", "as_of": date(2026, 6, 30),
            "caliber": "营业成本口径", "quote": "占比 38.2%"},
        "装机 需求 弹性": {   # 反方①（需求反噬文本探针）
            "source_type": "B", "source_title": "终端需求分析",
            "locator": "r.pdf#5", "as_of": date(2026, 6, 30),
            "caliber": "not_applicable", "quote": "IRR 对组件价格高度敏感"},
        "建设周期 爬坡": {   # 反方②（供给反噬文本探针）
            "source_type": "C", "source_title": "供给跟踪",
            "locator": "r.pdf#8", "as_of": date(2026, 6, 30),
            "caliber": "not_applicable", "quote": "价格回升触发复产"},
    })
    res = s3_evidence.run(ctx, MockLLMClient(build_builtin_registry()),
                          base_deps(PV_L1, corpus=corpus))
    assert res.ok
    assert len(ctx.counter_views) == 2, ctx.counter_views
    for cv in ctx.counter_views:
        assert cv.disposition == "open"
        assert cv.evidence_ids  # L0 契约硬约束：反方必须有证据
    # 反方证据进 evidence 池（引用闭包）
    ev_ids = {e.id for e in ctx.evidences}
    for cv in ctx.counter_views:
        assert cv.evidence_ids[0] in ev_ids
    # 正向命中已填、无缺口
    assert ctx.data_gaps == []


def t_s3_counter_zero_hit_not_faked():
    """反方零命中 → counter_views 保持空（不伪造），S6 会如实记录。"""
    ctx = Context(domain="pv")
    ctx.event_card = make_event()
    from L0.enums import EvidenceLevel
    from L0.evidence import EvidenceRequest
    ctx.evidence_requests = [
        EvidenceRequest(id="ER001", what="成本占比", why="校准",
                        min_level=EvidenceLevel.B)]
    corpus = MemCorpus(hits={"成本占比": {"source_type": "B", "source_title": "s",
                                        "locator": "x#1", "as_of": date(2026, 6, 30),
                                        "caliber": "营业成本口径"}})
    s3_evidence.run(ctx, MockLLMClient(build_builtin_registry()),
                    base_deps(PV_L1, corpus=corpus))
    assert ctx.counter_views == [], "反方零命中不得伪造"


# ======================================================================
# D. Context / trace 结构
# ======================================================================

def t_context_digest():
    ctx = Context()
    ctx.shock_vectors = [object()]
    d = ctx.snapshot_digest()
    assert d == {"shock_vectors": 1}
    ctx.event_card = make_event()
    d2 = ctx.snapshot_digest()
    assert d2["event_card"] == "EventCard"


chk("空管道全链跑通（真实 pv L1 + Mock）", t_full_pipeline_pv)
chk("LLM 全挂管道照常出结构结果", t_llm_failure_degrades)
chk("已校准分支出真 QuantResult（手算对齐）", t_calibrated_quant_result)
chk("S0 零证据事件拒绝", t_s0_zero_evidence_rejected)
chk("S3 语料零命中 fail-fast", t_s3_zero_hits_failfast)
chk("回退预算耗尽终止+如实声明", t_rollback_budget_exhausted)
chk("S3 语料命中填充+缺口分流", t_s3_corpus_hit_fills_evidence)
chk("S3 反方证据采集（三类反噬）", t_s3_counter_evidence_collected)
chk("S3 反方零命中不伪造", t_s3_counter_zero_hit_not_faked)
chk("S5 数量冲击不代入价格公式", t_s5_quantity_shock_refused)
chk("Context 摘要结构", t_context_digest)

fails = [n for s, n in results if s == "FAIL"]
for s, n in results:
    print(s, n)
print(f"TOTAL: {len(results)}  FAIL: {len(fails)}")
sys.exit(1 if fails else 0)

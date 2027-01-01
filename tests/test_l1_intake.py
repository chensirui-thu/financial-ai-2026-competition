# -*- coding: utf-8 -*-
"""tests/test_l1_intake.py — L1 数据充入器（tools/l1_intake）验证

覆盖：
  A. 五道门（schema / backlink / caliber / key / range）的 pass / fail / 归一化 / skip
  B. adjudicate 自动分级规则（多源一致 / 多源冲突 / 单源 B / 单源 C / REJECT / EXCEPTION）
  C. 端到端小样：模拟"两份年报 + 一份研报 + 一条幻觉 + 两条异常"
     走完 validate → adjudicate，打印裁决清单

运行：venv\\Scripts\\python tests\\test_l1_intake.py（exit 0 = 全过）
"""
import os
import shutil
import sys
import tempfile

import yaml

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_ROOT, "项目"))        # L0 / L2 契约与数据层
sys.path.insert(0, os.path.join(_ROOT, "数据充入"))     # tools.l1_intake（2026-09-20 迁出 项目/）

from L2.chain_query import ChainQuery  # noqa: E402
from tools.l1_intake.schemas import (  # noqa: E402
    Candidate,
    GateStatus,
    SourceRef,
    VerdictAction,
)
from tools.l1_intake.validate import (  # noqa: E402
    gate_backlink,
    gate_caliber,
    gate_key,
    gate_range,
    gate_schema,
    gate_unit,
    load_glossary_allowset,
    validate_candidate,
)
from tools.l1_intake.adjudicate import (  # noqa: E402
    AdjudicationPolicy,
    adjudicate,
    group_by_action,
)
from tools.l1_intake.ingest import ingest_pdf, sha256_of  # noqa: E402
from tools.l1_intake.apply import (  # noqa: E402
    ApplyError,
    EvidenceLedger,
    apply_manual_value,
    apply_threshold_value,
    apply_verdicts,
    check_writable,
)

L1_ROOT = os.path.join(_ROOT, "项目", "L1")
CQ = ChainQuery(L1_ROOT)
ALLOW = load_glossary_allowset(
    os.path.join(L1_ROOT, "ontology", "glossary.yaml")
)

SHA_A = "a" * 64
SHA_B = "b" * 64

PAGE_A = (
    "报告期内，公司硅片业务成本中硅料占营业成本比重为 55.2%，"
    "较上年下降 3.1 个百分点。"
)
PAGE_B = "公司成本构成表显示，硅料占硅片营业成本比例 53.7%。"
PAGE_B2 = "公司成本构成表显示，硅料占硅片营业成本比例 20%。"
PAGE_C = "研报测算，硅片环节 CR5 产能占比约 82%，行业集中度维持高位。"

PAGES = {
    "annual_a.pdf": PAGE_A,
    "annual_b.pdf": PAGE_B,
    "annual_b2.pdf": PAGE_B2,
    "report_x.pdf": PAGE_C,
}

results: list[tuple[str, str]] = []


def chk(name, fn):
    try:
        fn()
        results.append(("PASS", name))
    except Exception as e:  # noqa: BLE001
        results.append(("FAIL", f"{name}: {type(e).__name__}: {str(e)[:200]}"))


def _eq(actual, expected, msg=""):
    assert actual == expected, f"{msg} 期望 {expected!r}，实际 {actual!r}"


def _approx(actual, expected, tol=1e-9, msg=""):
    assert abs(actual - expected) <= tol, (
        f"{msg} 期望 ≈{expected!r}，实际 {actual!r}"
    )


def cand(**over) -> Candidate:
    """基准候选：硅料→硅片 cost_share（B 级年报 A，回链通过）。"""
    base = dict(
        target_key="edge:seg_polysilicon->seg_wafer.cost_share",
        value=0.552,
        value_raw="55.2%",
        caliber="营业成本口径（硅料采购）",
        as_of="2025-12-31",
        source=SourceRef(
            file="annual_a.pdf",
            sha256=SHA_A,
            page=47,
            quote="硅料占营业成本比重为 55.2%",
            source_level="B",
        ),
    )
    base.update(over)
    return Candidate(**base)


def cand_b(**over) -> Candidate:
    """第二来源候选：同键，年报 B，53.7%。"""
    base = dict(
        target_key="edge:seg_polysilicon->seg_wafer.cost_share",
        value=0.537,
        value_raw="53.7%",
        caliber="营业成本口径（硅料采购）",
        as_of="2025-12-31",
        source=SourceRef(
            file="annual_b.pdf",
            sha256=SHA_B,
            page=52,
            quote="硅料占硅片营业成本比例 53.7%",
            source_level="B",
        ),
    )
    base.update(over)
    return Candidate(**base)


def cand_cr5() -> Candidate:
    """C 级研报候选：硅片 CR5。"""
    return Candidate(
        target_key="segment:seg_wafer.cr5",
        value=0.82,
        value_raw="82%",
        caliber="集中度口径",
        as_of="2026-06-30",
        source=SourceRef(
            file="report_x.pdf",
            sha256="c" * 64,
            page=8,
            quote="硅片环节 CR5 产能占比约 82%",
            source_level="C",
        ),
        extractor_confidence=0.6,
    )


PAGE_SCAN = "行业集中度：前五家企业合计占比约 68%，较去年提升 2 个百分点。"


def cand_vision(**over) -> Candidate:
    """vision 通道候选：扫描年报第 12 页，多模态直读（B 级）。"""
    base = dict(
        target_key="segment:seg_polysilicon.cr5",
        value=0.68,
        value_raw="68%",
        caliber="集中度口径",
        as_of="2025-12-31",
        source=SourceRef(
            file="scan_annual.pdf",
            sha256="d" * 64,
            page=12,
            quote="前五家企业合计占比约 68%",
            source_level="B",
            kind="vision",
            render_path="render/scan_annual.p012.png",
        ),
    )
    base.update(over)
    return Candidate(**base)


def cand_ocr(**over) -> Candidate:
    """ocr 通道候选：同页经本地 OCR 得到文本（B 级）。"""
    base = dict(
        target_key="segment:seg_polysilicon.cr5",
        value=0.68,
        value_raw="68%",
        caliber="集中度口径",
        as_of="2025-12-31",
        source=SourceRef(
            file="scan_annual.pdf",
            sha256="d" * 64,
            page=12,
            quote="前五家企业合计占比约 68%",
            source_level="B",
            kind="ocr",
        ),
    )
    base.update(over)
    return Candidate(**base)


def v(c: Candidate, page: str):
    return validate_candidate(c, page_text=page, cq=CQ, allowset=ALLOW)


# ---------------------------------------------------------------------------
# A. 五道门
# ---------------------------------------------------------------------------

def run_gate_tests():
    chk("A1 schema：齐备 → PASS", lambda: _eq(
        gate_schema(cand()).status, GateStatus.PASS))

    def a2():
        c = cand(source=SourceRef(
            file="annual_a.pdf", sha256=SHA_A, page=47, quote="", source_level="B"))
        g = gate_schema(c)
        _eq(g.status, GateStatus.FAIL, "缺 quote")
        assert "quote" in g.detail
    chk("A2 schema：缺摘录 → FAIL", a2)

    def a3():
        c = cand(source=SourceRef(
            file="annual_a.pdf", sha256="xyz", page=47,
            quote="硅料占营业成本比重为 55.2%", source_level="D"))
        g = gate_schema(c)
        _eq(g.status, GateStatus.FAIL, "sha 格式+级别值域")
        assert "sha256" in g.detail and "source_level" in g.detail
    chk("A3 schema：坏哈希/坏级别 → FAIL", a3)

    chk("A4 backlink：正常回链 → PASS", lambda: _eq(
        gate_backlink(cand(), PAGE_A).status, GateStatus.PASS))

    def a5():
        c = cand(source=SourceRef(
            file="annual_a.pdf", sha256=SHA_A, page=47,
            quote="公司硅料成本占比 66.6%", source_level="B"))
        g = gate_backlink(c, PAGE_A)
        _eq(g.status, GateStatus.FAIL, "编造摘录")
        assert "编造" in g.detail
    chk("A5 backlink：编造摘录 → FAIL", a5)

    def a6():
        c = cand(value_raw="66.6%")
        g = gate_backlink(c, PAGE_A)
        _eq(g.status, GateStatus.FAIL, "幻觉数字")
        assert "幻觉" in g.detail
    chk("A6 backlink：幻觉数字 → FAIL", a6)

    def a7():
        c = cand(value=0.70)
        _eq(gate_backlink(c, PAGE_A).status, GateStatus.FAIL, "换算/转录错")
    chk("A7 backlink：值与摘录不符 → FAIL", a7)

    def a8():
        c = cand(
            value_raw="５５.２％",
            source=SourceRef(
                file="annual_a.pdf", sha256=SHA_A, page=47,
                quote="硅料占营业成本比重为55.2％  ", source_level="B"),
        )
        _eq(gate_backlink(c, PAGE_A).status, GateStatus.PASS, "全角/空白归一化")
    chk("A8 backlink：全角与空白归一化 → PASS", a8)

    def a9():
        _eq(gate_backlink(cand(), "").status, GateStatus.FAIL, "无原文必须拒")
    chk("A9 backlink：缺原文文本 → FAIL（不可跳过）", a9)

    chk("A10 caliber：命中词条 → PASS", lambda: _eq(
        gate_caliber(cand(), ALLOW).status, GateStatus.PASS))
    chk("A11 caliber：命中别名（CR5口径）→ PASS", lambda: _eq(
        gate_caliber(cand(caliber="CR5口径（产能）"), ALLOW).status,
        GateStatus.PASS))
    chk("A12 caliber：未命中 → FAIL", lambda: _eq(
        gate_caliber(cand(caliber="成本占比口径"), ALLOW).status,
        GateStatus.FAIL))
    chk("A13 caliber：保留值 not_applicable → PASS", lambda: _eq(
        gate_caliber(cand(caliber="not_applicable"), ALLOW).status,
        GateStatus.PASS))

    chk("A14 key：真实条目 → PASS", lambda: _eq(
        gate_key(cand(), CQ).status, GateStatus.PASS))

    def a15():
        c = cand(target_key="edge:seg_wafer->seg_polysilicon.cost_share")
        g = gate_key(c, CQ)
        _eq(g.status, GateStatus.FAIL, "反向边不存在")
        assert "无此条目" in g.detail
    chk("A15 key：拓扑外/不存在条目 → FAIL", a15)

    def a16():
        c = cand(target_key="edge:xyz.cost_share")
        g = gate_key(c, CQ)
        _eq(g.status, GateStatus.FAIL, "拼键格式非法")
        assert "格式非法" in g.detail
    chk("A16 key：拼键格式非法 → FAIL", a16)

    chk("A17 range：0.552 → PASS", lambda: _eq(
        gate_range(cand()).status, GateStatus.PASS))

    def a18():
        c = cand(value=55.2)
        g = gate_range(c)
        _eq(g.status, GateStatus.FAIL, "百分数写法越界")
        assert "超出" in g.detail
    chk("A18 range：百分数写法 → FAIL", a18)

    def a19():
        c = cand(target_key="segment:seg_wafer.unknown_metric")
        _eq(gate_range(c).status, GateStatus.SKIP, "无规则跳过")
    chk("A19 range：无规则参数名 → SKIP", a19)


# ---------------------------------------------------------------------------
# H. 单位门（unit：真实案例——mg/W 冒充 mg/片）
# ---------------------------------------------------------------------------

def run_unit_gate_tests():
    def h1():
        # 真实案例复现：银耗 4mg/W（每瓦）配 mg/片 口径 → 必须拦
        c = Candidate(
            target_key="segment:seg_silverpaste.silver_per_cell",
            value=4.0, value_raw="4mg/W", unit="mg/W",
            caliber="银耗口径（按主流电池技术路线分别校准，mg/片）",
            as_of="2025-12-31",
            source=SourceRef(file="tw.pdf", sha256="a" * 64, page=17,
                             quote="银耗降至4mg/W 以下", source_level="B"))
        g = gate_unit(c)
        _eq(g.status, GateStatus.FAIL, "mg/W 必须拦")
        assert "单位混用" in g.detail
    chk("H1 unit 门：mg/W 冒充 mg/片 → FAIL（真实案例）", h1)

    def h2():
        c = Candidate(
            target_key="segment:seg_silverpaste.silver_per_cell",
            value=90.0, value_raw="90mg/片", unit="mg/片",
            caliber="银耗口径（mg/片）", as_of="2025-12-31",
            source=SourceRef(file="x.pdf", sha256="a" * 64, page=1,
                             quote="q", source_level="B"))
        _eq(gate_unit(c).status, GateStatus.PASS, "mg/片 放行")
    chk("H2 unit 门：正确单位 mg/片 → PASS", h2)

    def h3():
        c = cand()  # 未报 unit
        _eq(gate_unit(c).status, GateStatus.SKIP, "未报单位 → SKIP")
    chk("H3 unit 门：未报单位 → SKIP（提示补）", h3)

    def h4():
        # 端到端：mg/W 候选进裁决 → 异常队列（人裁而非自动入库）
        c = Candidate(
            target_key="segment:seg_silverpaste.silver_per_cell",
            value=4.0, value_raw="4mg/W", unit="mg/W",
            caliber="银耗口径（mg/片）", as_of="2025-12-31",
            source=SourceRef(file="tw.pdf", sha256="a" * 64, page=17,
                             quote="银耗降至4mg/W 以下", source_level="B"))
        r = validate_candidate(c, page_text="银耗降至4mg/W 以下", cq=CQ,
                               allowset=ALLOW)
        assert not r.ok
        _eq(adjudicate([r])[0].action, VerdictAction.EXCEPTION)
    chk("H4 unit 门端到端：单位混用 → 异常队列（不自动入库）", h4)


# ---------------------------------------------------------------------------
# I. 中文数字回链（真实案例：研报"两成"被误拒 → 2026-09-21 修复）
# ---------------------------------------------------------------------------

def run_cn_number_tests():
    from tools.l1_intake.validate import cn_values_in  # noqa: PLC0415

    def i1():
        _approx(cn_values_in("硅粉约两成")[0], 0.2)
        _approx(cn_values_in("电力占比约三分之一")[0], 1 / 3, tol=1e-6)
        _approx(cn_values_in("百分之三十")[0], 0.30)
        vals = cn_values_in("占比随地区与季节在30%-45%区间波动")
        assert any(abs(x - 0.3) < 1e-9 for x in vals), vals
        assert any(abs(x - 0.45) < 1e-9 for x in vals), vals
        vals2 = cn_values_in("硅粉成本次之，约占总成本两至三成")
        assert any(abs(x - 0.2) < 1e-9 for x in vals2), vals2
        assert any(abs(x - 0.3) < 1e-9 for x in vals2), vals2
    chk("I1 cn_values_in：成/百分之/分数/区间解析", i1)

    def i2():
        # 真实案例复现：华泰研报"硅粉约两成" → 0.2 应回链通过（修复前被拒）
        page = ("棒状硅（改良西门子法）成本中电力占比最高，约三分之一，"
                "硅粉约两成，折旧与人工辅料各约占两成，三费占比约8%")
        c = Candidate(
            target_key="edge:seg_industrialsilicon->seg_polysilicon.cost_share",
            value=0.2, value_raw="两成", unit="",
            caliber="营业成本口径（还原工序）", as_of="2026-09-14",
            source=SourceRef(file="华泰.pdf", sha256="e" * 64, page=3,
                             quote="硅粉约两成", source_level="C"))
        g = gate_backlink(c, page)
        _eq(g.status, GateStatus.PASS, "中文数字应回链通过")
    chk("I2 真实案例：研报『两成』→ 回链 PASS（修复前误拒）", i2)

    def i3():
        # 区间表达：两至三成 → 0.2 与 0.3 都应可用
        page = "硅粉成本次之，约占总成本两至三成。"
        c = Candidate(
            target_key="edge:seg_industrialsilicon->seg_polysilicon.cost_share",
            value=0.2, value_raw="两至三成", unit="",
            caliber="营业成本口径（还原工序）", as_of="2026-09-14",
            source=SourceRef(file="华泰.pdf", sha256="e" * 64, page=3,
                             quote="约占总成本两至三成", source_level="C"))
        _eq(gate_backlink(c, page).status, GateStatus.PASS, "区间左端")
        c2 = Candidate(**{**c.__dict__, "value": 0.3})
        _eq(gate_backlink(c2, page).status, GateStatus.PASS, "区间右端")
    chk("I3 区间表达：两至三成 → 0.2/0.3 均通过", i3)

    def i4():
        # 中文数字不能放水：编造的"八成"（原文没有）依然拒收
        page = "硅粉约两成，三费占比约8%。"
        c = Candidate(
            target_key="edge:seg_industrialsilicon->seg_polysilicon.cost_share",
            value=0.8, value_raw="八成", unit="",
            caliber="营业成本口径（还原工序）", as_of="2026-09-14",
            source=SourceRef(file="华泰.pdf", sha256="e" * 64, page=3,
                             quote="硅粉约两成", source_level="C"))
        _eq(gate_backlink(c, page).status, GateStatus.FAIL, "幻觉中文数字仍拦")
    chk("I4 纪律不放水：编造中文数字（八成）仍拒收", i4)


# ---------------------------------------------------------------------------
# J. 推算门（2026-09-21 放开 LLM 简易计算：扣减/加总，复算兜底）
# ---------------------------------------------------------------------------

PAGE_DERIV = ("多晶硅生产成本中电力约40%，硅粉约25%，"
              "折旧与人工辅料各约占两成，三费占比约8%。")


def run_derivation_tests():
    from tools.l1_intake.validate import eval_derivation  # noqa: PLC0415

    def j1():
        _approx(eval_derivation("1 - 0.40 - 0.25"), 0.35)
        _approx(eval_derivation("(1 - 0.4) * 0.5"), 0.30)
        _approx(eval_derivation("0.2 + 0.2 + 0.08"), 0.48)
        # 安全性：名称/函数/属性一律拒绝
        assert eval_derivation("__import__('os')") is None
        assert eval_derivation("a + 1") is None
        assert eval_derivation("1 / 0") is None
        assert eval_derivation("") is None
    chk("J1 eval_derivation：四则运算求值 + 注入拦截", j1)

    def j2():
        # 真实场景：总成本扣除电力与硅粉 → 其余项占比（LLM 可做的简易推算）
        c = Candidate(
            target_key="edge:seg_industrialsilicon->seg_polysilicon.cost_share",
            value=0.35, value_raw="",
            derivation="1 - 0.40 - 0.25",
            derivation_inputs=("40%", "25%"),
            caliber="营业成本口径（还原工序）", as_of="2026-09-14",
            source=SourceRef(file="华泰.pdf", sha256="e" * 64, page=3,
                             quote="电力约40%，硅粉约25%", source_level="C"))
        r = validate_candidate(c, page_text=PAGE_DERIV, cq=CQ, allowset=ALLOW)
        assert r.ok, [g.detail for g in r.failed]
        _eq(r.gate("derivation").status, GateStatus.PASS)
        _eq(r.gate("backlink").status, GateStatus.PASS, "原料回链")
    chk("J2 推算候选：扣减场景全链通过（复算+原料回链）", j2)

    def j3():
        # 算错：算式得 0.35 但 value 报 0.40 → derivation 门 FAIL → 拒收
        c = Candidate(
            target_key="edge:seg_industrialsilicon->seg_polysilicon.cost_share",
            value=0.40, value_raw="",
            derivation="1 - 0.40 - 0.25",
            derivation_inputs=("40%", "25%"),
            caliber="营业成本口径（还原工序）", as_of="2026-09-14",
            source=SourceRef(file="华泰.pdf", sha256="e" * 64, page=3,
                             quote="电力约40%，硅粉约25%", source_level="C"))
        r = validate_candidate(c, page_text=PAGE_DERIV, cq=CQ, allowset=ALLOW)
        _eq(r.gate("derivation").status, GateStatus.FAIL)
        _eq(adjudicate([r])[0].action, VerdictAction.REJECT, "算错拒收")
    chk("J3 复算兜底：算错的推算 → 拒收（不给翻案）", j3)

    def j4():
        # 原料幻觉：算式里的原料原文没有 → backlink FAIL（text 通道拒收）
        c = Candidate(
            target_key="edge:seg_industrialsilicon->seg_polysilicon.cost_share",
            value=0.35, value_raw="",
            derivation="1 - 0.40 - 0.25",
            derivation_inputs=("40%", "99%"),   # 99% 原文不存在
            caliber="营业成本口径（还原工序）", as_of="2026-09-14",
            source=SourceRef(file="华泰.pdf", sha256="e" * 64, page=3,
                             quote="电力约40%，硅粉约25%", source_level="C"))
        r = validate_candidate(c, page_text=PAGE_DERIV, cq=CQ, allowset=ALLOW)
        _eq(r.gate("backlink").status, GateStatus.FAIL, "原料幻觉")
        assert "推算原料" in r.gate("backlink").detail
    chk("J4 原料幻觉：推算原料未在原文 → 拒收", j4)

    def j5():
        # schema：推算候选缺算式原料 / 给了原料没算式 → FAIL
        c1 = Candidate(
            target_key="segment:seg_wafer.cr5", value=0.5, value_raw="",
            derivation="1 - 0.5", derivation_inputs=(),
            caliber="集中度口径", as_of="2026-06-30",
            source=SourceRef(file="x.pdf", sha256="e" * 64, page=1,
                             quote="q", source_level="B"))
        _eq(gate_schema(c1).status, GateStatus.FAIL, "缺原料")
        c2 = Candidate(
            target_key="segment:seg_wafer.cr5", value=0.5, value_raw="",
            derivation="", derivation_inputs=("50%",),
            caliber="集中度口径", as_of="2026-06-30",
            source=SourceRef(file="x.pdf", sha256="e" * 64, page=1,
                             quote="q", source_level="B"))
        _eq(gate_schema(c2).status, GateStatus.FAIL, "有原料无算式")
    chk("J5 schema：推算候选的算式/原料配对校验", j5)

    def j6():
        # 直接抄录候选：derivation 门 SKIP（不受影响，向后兼容）
        r = v(cand(), PAGE_A)
        _eq(r.gate("derivation").status, GateStatus.SKIP)
        assert r.ok
    chk("J6 兼容：直接抄录候选 derivation 门 SKIP", j6)


# ---------------------------------------------------------------------------
# K. 人工通道（异常裁决 / 人工填报——apply_manual_value）
# ---------------------------------------------------------------------------

def run_manual_tests():
    def k1():
        # 有证据的人工裁决 → calibrated + E 号 + 审计留痕
        with tempfile.TemporaryDirectory() as td:
            l1, runs = _mk_l1_copy(
                td, reset_keys=("edge:seg_polysilicon->seg_wafer.cost_share",))
            src = SourceRef(
                file="annual_a.pdf", sha256=SHA_A, page=47,
                quote="硅料占营业成本比重为 55.2%", source_level="B")
            rec = apply_manual_value(
                l1_root=l1, runs_dir=runs,
                param_key="edge:seg_polysilicon->seg_wafer.cost_share",
                value=0.552, as_of="2025-12-31", source=src,
                note="人工核对原文后确认", decided_by="human-review")
            _eq(rec["after"]["status"], "calibrated")
            _eq(len(rec["after"]["evidence_ids"]), 1)
            cq2 = ChainQuery(l1)
            r = cq2.get_param(
                "edge:seg_polysilicon->seg_wafer.cost_share")
            _approx(r.value, 0.552)
            _eq(r.status.value, "calibrated")
            # 审计日志落盘
            assert os.path.exists(os.path.join(
                runs, "manual", "manual_log.jsonl"))
            assert os.path.exists(os.path.join(
                runs, "evidence_ledger.csv"))
    chk("K1 人工裁决（有证据）→ calibrated + E 号 + 审计", k1)

    def k2():
        # 无证据的人工判断 → 强制 prior_uncalibrated（纪律：无证据不 calibrated）
        with tempfile.TemporaryDirectory() as td:
            l1, runs = _mk_l1_copy(
                td, reset_keys=("segment:seg_wafer.cr5",))
            rec = apply_manual_value(
                l1_root=l1, runs_dir=runs,
                param_key="segment:seg_wafer.cr5",
                value=0.85, as_of="2026-06-30", source=None,
                note="行业经验估计", decided_by="human-fill")
            _eq(rec["after"]["status"], "prior_uncalibrated")
            cq2 = ChainQuery(l1)
            r = cq2.get_param("segment:seg_wafer.cr5")
            _approx(r.value, 0.85)
            _eq(r.status.value, "prior_uncalibrated")
    chk("K2 人工填报（无证据）→ 强制 prior_uncalibrated", k2)

    def k3():
        # 无证据却指定 calibrated → 拒绝（纪律执法）
        with tempfile.TemporaryDirectory() as td:
            l1, runs = _mk_l1_copy(td)
            try:
                apply_manual_value(
                    l1_root=l1, runs_dir=runs,
                    param_key="segment:seg_wafer.cr5",
                    value=0.85, as_of="2026-06-30", source=None,
                    status="calibrated")
                raise AssertionError("无证据 calibrated 没拦住")
            except ApplyError as e:
                assert "无证据不能标 calibrated" in str(e)
    chk("K3 纪律执法：无证据指定 calibrated → 拒绝", k3)

    def k4():
        # 白名单仍生效：人工通道也不能写 chains/glossary
        with tempfile.TemporaryDirectory() as td:
            l1, runs = _mk_l1_copy(td)
            try:
                check_writable(os.path.join(l1, "chains", "pv.yaml"), l1)
                raise AssertionError("白名单没拦住")
            except ApplyError:
                pass
    chk("K4 白名单对人工通道同样生效", k4)

    def k5():
        # 覆盖保护放松但留痕：人工覆盖已 calibrated 值 → 成功且标记
        with tempfile.TemporaryDirectory() as td:
            l1, runs = _mk_l1_copy(
                td, reset_keys=("segment:seg_wafer.cr5",))
            src = SourceRef(file="a.pdf", sha256="a" * 64, page=1,
                            quote="q", source_level="B")
            apply_manual_value(
                l1_root=l1, runs_dir=runs,
                param_key="segment:seg_wafer.cr5",
                value=0.85, as_of="2026-06-30", source=src)
            rec2 = apply_manual_value(
                l1_root=l1, runs_dir=runs,
                param_key="segment:seg_wafer.cr5",
                value=0.87, as_of="2026-06-30", source=src,
                note="复核后修正")
            _eq(rec2["overrode_calibrated"], True, "覆盖标记留痕")
            cq2 = ChainQuery(l1)
            _approx(cq2.get_param("segment:seg_wafer.cr5").value, 0.87)
    chk("K5 人工覆盖已校准值 → 允许 + overrode 标记留痕", k5)


# ---------------------------------------------------------------------------
# L. 异常清单解析与裁决交互（2026-09-22 真实数据抓出的两个 bug 回归）
# ---------------------------------------------------------------------------

_EXC_SAMPLE = """# 异常队列（待人工裁决）

## segment:seg_wafer.cr5
- 结论：待裁决——caliber: 口径前缀 '国内产量CR5' 未命中 glossary（人裁）
- 来源：东海证券_光伏行业研究框架专题报告_20241112.pdf 第21页（B 级 / text）
  原文：2023 年国内硅片环节集中度为63.31%。
- 候选值：0.6331（原文串 63.31%）
- 数据时点：2023-12-31

## edge:seg_wafer->seg_cell.cost_share
- 结论：待裁决——caliber: 口径前缀 '硅片成本占电池生产成本比重' 未命中
- 来源：川财证券_光伏原材料系列专题.pdf 第6页（B 级 / text）
  原文：硅片成本由P 型的58%下降至N 型的50%。
- 候选值：0.35（原文串 ）
- 推算：1 - 0.40 - 0.25（原料：40%、25%）
- 数据时点：2024-11-12
"""


def run_review_tests():
    from tools.l1_intake.cli import _best_source, _parse_exceptions  # noqa: PLC0415

    def l1():
        items = _parse_exceptions(_EXC_SAMPLE)
        _eq(len(items), 2, "两条解析")
        a = items[0]
        _eq(a["param_key"], "segment:seg_wafer.cr5")
        # 关键回归：前缀切片必须精确——不得多截冒号（2026-09-22 bug）
        assert a["reason"].startswith("待裁决——caliber:"), a["reason"]
        assert not a["reason"].startswith("："), "多截了冒号"
        assert a["sources"], "来源有解析到"
        assert not a["sources"][0].startswith("："), "来源多截冒号"
        _eq(a["value"], "0.6331")
        _eq(a["value_raw"], "63.31%")
        _eq(a["as_of"], "2023-12-31")
    chk("L1 异常解析：前缀精确切片（回归：冒号多截）", l1)

    def l2():
        items = _parse_exceptions(_EXC_SAMPLE)
        b = items[1]
        # 空原文串（推算候选）也要解析出 value
        _eq(b["value"], "0.35")
        _eq(b["value_raw"], "", "空原文串")
        assert b.get("derivation"), "推算行解析"
    chk("L2 异常解析：推算候选（空原文串）不丢值", l2)

    def l3():
        items = _parse_exceptions(_EXC_SAMPLE)
        src = _best_source(items[0])
        assert src, "来源锚点提取成功"
        _eq(src["source"].file, "东海证券_光伏行业研究框架专题报告_20241112.pdf")
        _eq(src["source"].page, 21)
        _eq(src["source"].source_level, "B")
        assert src["source"].quote, "摘录提取"
    chk("L3 来源锚点：文件/页码/级别/摘录提取", l3)

    def l4():
        # 无文件或无摘录 → 返回空（人工写回将降级 prior——纪律）
        items = _parse_exceptions(
            "## x.y\n- 结论：c\n- 候选值：0.5（原文串 50%）\n")
        _eq(_best_source(items[0]), {})
    chk("L4 无证据来源 → 空锚点（写回降级 prior）", l4)


# ---------------------------------------------------------------------------
# M. 输出预算（2026-09-22 真实故障：推理模型思考吃光预算 → 正文空 → 全批失败）
# ---------------------------------------------------------------------------

def run_token_budget_tests():
    def m1():
        # CLI 默认输出预算必须足够大（推理模型思考 + 正文）
        import inspect  # noqa: PLC0415

        from tools.l1_intake import cli as cli_mod  # noqa: PLC0415
        src = inspect.getsource(cli_mod._build_llm)
        assert "16384" in src, "默认预算须为 16384（推理模型余量）"
        assert "max_output_tokens" in src
    chk("M1 CLI 默认输出预算 ≥16384（推理模型防饿死）", m1)

    def m2():
        # 端到端：CLI 构建的 LLM 配置确实带上大预算（mock 分支不读 env，
        # 这里直接验证 _build_llm 对真实分支的覆盖逻辑）
        import argparse  # noqa: PLC0415

        from L4.client import LLMConfig  # noqa: PLC0415

        args = argparse.Namespace(
            mock=False, model="deepseek-flash", base_url=None,
            api_key="sk-test", max_tokens=None)
        overrides = {}
        if getattr(args, "model", None):
            overrides["model"] = args.model
        if getattr(args, "api_key", None):
            overrides["api_key"] = args.api_key
        overrides["max_output_tokens"] = (
            getattr(args, "max_tokens", None) or 16384)
        cfg = LLMConfig.from_env(**overrides)
        _eq(cfg.max_output_tokens, 16384)
        _eq(cfg.model, "deepseek-flash")
    chk("M2 预算覆盖逻辑：--max-tokens 未给时取 16384", m2)

    def m3():
        # --max-tokens 显式给值时尊重用户（可用于省成本实验）
        import argparse  # noqa: PLC0415

        from L4.client import LLMConfig  # noqa: PLC0415

        args = argparse.Namespace(
            mock=False, model=None, base_url=None, api_key="sk-test",
            max_tokens=4096)
        overrides = {}
        if getattr(args, "model", None):
            overrides["model"] = args.model
        if getattr(args, "api_key", None):
            overrides["api_key"] = args.api_key
        overrides["max_output_tokens"] = (
            getattr(args, "max_tokens", None) or 16384)
        cfg = LLMConfig.from_env(**overrides)
        _eq(cfg.max_output_tokens, 4096)
    chk("M3 --max-tokens 显式值优先（省成本实验通道）", m3)


# ---------------------------------------------------------------------------
# N. CMD 重定向陷阱（2026-09-22 用户实测：l1 fill edge:a->b.x 1.08 无显示无写入）
# ---------------------------------------------------------------------------

def run_redirect_trap_tests():
    from tools.l1_intake.cli import (  # noqa: PLC0415
        _cmd_redirect_hint, _range_warning,
    )

    def n1():
        # 被 CMD 截断的键（末尾是 '-'）→ 提示重定向陷阱 + 引号修法
        h = _cmd_redirect_hint("edge:seg_industrialsilicon-")
        assert "重定向陷阱" in h, h
        assert "引号" in h or '"' in h
        # 正常键 → 无提示
        _eq(_cmd_redirect_hint("edge:seg_a->seg_b.cost_share"), "")
        _eq(_cmd_redirect_hint("segment:seg_wafer.cr5"), "")
    chk("N1 重定向陷阱检测：截断键 → 提示 + 引号修法", n1)

    def n2():
        # 区间提醒（不拦）：pass_through 上限 2026-09-26 放宽至 2.0
        # （超额转嫁为真实业务情形）——2.5 越护栏提示，1.15 合法无提示
        w = _range_warning("edge:seg_a->seg_b.pass_through", 2.5)
        assert w and "超出" in w, w
        _eq(_range_warning("edge:seg_a->seg_b.pass_through", 1.15), "",
            "超额转嫁（≤2.0）不提示——真实业务情形")
        _eq(_range_warning("edge:seg_a->seg_b.pass_through", 0.6), "")
        # cost_share 仍限 [0,1]（占比是不变量）
        assert "超出" in _range_warning("x.cost_share", 1.5)
        _eq(_range_warning("x.unknown_param", 999), "", "无规则不提示")
    chk("N2 区间提醒：超 sanity 区间 → 提示（不拦）", n2)

    def n3():
        # 端到端：用截断键跑 fill → stderr 输出提示（重定向场景可见）
        import io  # noqa: PLC0415
        import contextlib  # noqa: PLC0415
        import argparse  # noqa: PLC0415

        from tools.l1_intake.cli import cmd_fill  # noqa: PLC0415

        args = argparse.Namespace(
            param_key="edge:seg_industrialsilicon-", value="1.08",
            as_of=None, evidence_file=None, quote=None, page=None,
            level="B", note=None, yes=True)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = cmd_fill(args)
        _eq(rc, 1, "非法键返回 1")
        assert "重定向陷阱" in err.getvalue(), "提示走 stderr（重定向可见）"
    chk("N3 端到端：非法键 → stderr 提示（CMD 重定向下可见）", n3)


# ---------------------------------------------------------------------------
# B. adjudicate 分级规则
# ---------------------------------------------------------------------------

def run_adjudicate_tests():
    def b1():
        rs = [v(cand(), PAGE_A), v(cand_b(), PAGE_B)]
        vs = adjudicate(rs)
        _eq(len(vs), 1, "同键两组并一条")
        _eq(vs[0].action, VerdictAction.AUTO_CALIBRATED)
        _eq(vs[0].planned_status, "calibrated")
        _approx(vs[0].agreed_value, 0.5445, tol=1e-6, msg="中位数")
        _eq(len(vs[0].cand_ids), 2, "两个候选入组")
    chk("B1 多源一致 → AUTO_CALIBRATED（取中位）", b1)

    def b2():
        b2c = cand_b(value=0.20, value_raw="20%",
                     source=SourceRef(
                         file="annual_b2.pdf", sha256=SHA_B, page=52,
                         quote="硅料占硅片营业成本比例 20%", source_level="B"))
        vs = adjudicate([v(cand(), PAGE_A), v(b2c, PAGE_B2)])
        _eq(len(vs), 1)
        _eq(vs[0].action, VerdictAction.EXCEPTION)
        assert "冲突" in vs[0].note
    chk("B2 多源冲突（离散超限）→ EXCEPTION", b2)

    def b3():
        vs = adjudicate([v(cand(), PAGE_A)])
        _eq(len(vs), 1)
        _eq(vs[0].action, VerdictAction.AUTO_CALIBRATED, "单源 B 级直录")
        _approx(vs[0].agreed_value, 0.552)
    chk("B3 单源 B 级 → AUTO_CALIBRATED", b3)

    def b4():
        vs = adjudicate([v(cand_cr5(), PAGE_C)])
        _eq(len(vs), 1)
        _eq(vs[0].action, VerdictAction.AUTO_PRIOR, "单源 C 级")
        _eq(vs[0].planned_status, "prior_uncalibrated")
    chk("B4 单源 C 级 → AUTO_PRIOR", b4)

    def b5():
        bad = cand(source=SourceRef(
            file="annual_a.pdf", sha256=SHA_A, page=47,
            quote="公司硅料成本占比 66.6%", source_level="B"))
        vs = adjudicate([v(bad, PAGE_A)])
        _eq(len(vs), 1)
        _eq(vs[0].action, VerdictAction.REJECT, "幻觉 → 拒收")
        assert "backlink" in vs[0].note
    chk("B5 回链失败 → REJECT（不给翻案）", b5)

    def b6():
        vs = adjudicate([v(cand(caliber="成本占比口径"), PAGE_A)])
        _eq(vs[0].action, VerdictAction.EXCEPTION, "口径存疑 → 人裁")
    chk("B6 口径未命中 → EXCEPTION", b6)

    def b7():
        vs = adjudicate([v(cand(value=55.2), PAGE_A)])
        _eq(vs[0].action, VerdictAction.EXCEPTION, "量纲越界 → 人裁")
    chk("B7 量纲越界 → EXCEPTION", b7)

    def b8():
        # 政策可调：离散度上限收紧后，原本一致的组变冲突
        pol = AdjudicationPolicy(spread_max=0.01)
        vs = adjudicate([v(cand(), PAGE_A), v(cand_b(), PAGE_B)], policy=pol)
        _eq(vs[0].action, VerdictAction.EXCEPTION, "阈值收紧生效")
    chk("B8 policy 可调：spread_max 收紧 → 一致转冲突", b8)


# ---------------------------------------------------------------------------
# D. 多模态通道（vision / OCR）
# ---------------------------------------------------------------------------

def run_multimodal_tests():
    def d1():
        # vision 无文本参照：回链 SKIP + 分级封顶（B 级本可单源直录）
        r = v(cand_vision(), "")
        _eq(r.gate("backlink").status, GateStatus.SKIP, "无参照 SKIP")
        vs = adjudicate([r])
        _eq(len(vs), 1)
        _eq(vs[0].action, VerdictAction.AUTO_PRIOR, "封顶 prior")
        _eq(vs[0].planned_status, "prior_uncalibrated")
        assert "封顶" in vs[0].note
    chk("D1 vision 无文本参照 → 封顶 prior（不自动 calibrated）", d1)

    def d2():
        # vision 有文本参照且一致 → 三级交叉 PASS
        _eq(v(cand_vision(), PAGE_SCAN).gate("backlink").status, GateStatus.PASS)
    chk("D2 vision + 文本参照一致 → 回链 PASS（交叉验证）", d2)

    def d3():
        # vision 与参照矛盾 → FAIL → EXCEPTION（图像误读嫌疑，人裁而非拒收）
        bad = cand_vision(value=0.75, value_raw="75%")
        r = v(bad, PAGE_SCAN)
        _eq(r.gate("backlink").status, GateStatus.FAIL)
        _eq(adjudicate([r])[0].action, VerdictAction.EXCEPTION)
    chk("D3 vision 与参照矛盾 → EXCEPTION（不是拒收）", d3)

    def d4():
        # ocr 回链失败 → EXCEPTION（OCR 噪声嫌疑，不判幻觉）
        bad = cand_ocr(value=0.99, value_raw="99%")
        _eq(adjudicate([v(bad, PAGE_SCAN)])[0].action, VerdictAction.EXCEPTION)
    chk("D4 ocr 回链失败 → EXCEPTION（OCR 噪声不判幻觉）", d4)

    def d5():
        # text 通道幻觉照旧拒收——纪律不因多模态松动
        bad = cand(source=SourceRef(
            file="annual_a.pdf", sha256=SHA_A, page=47,
            quote="公司硅料成本占比 66.6%", source_level="B"))
        _eq(adjudicate([v(bad, PAGE_A)])[0].action, VerdictAction.REJECT)
    chk("D5 text 通道幻觉仍 REJECT（纪律不松动）", d5)

    def d6():
        bad = cand(source=SourceRef(
            file="x.pdf", sha256=SHA_A, page=1, quote="q123",
            source_level="B", kind="xray"))
        _eq(gate_schema(bad).status, GateStatus.FAIL, "kind 值域")
    chk("D6 kind 非法值 → schema FAIL", d6)

    def d7():
        # vision 缺图像锚点 → schema FAIL（复核依据必填）
        bad = cand_vision(source=SourceRef(
            file="scan_annual.pdf", sha256="d" * 64, page=12,
            quote="前五家企业合计占比约 68%", source_level="B", kind="vision"))
        g = gate_schema(bad)
        _eq(g.status, GateStatus.FAIL)
        assert "render_path" in g.detail
    chk("D7 vision 缺图像锚点 → schema FAIL", d7)


# ---------------------------------------------------------------------------
# E. 输入层（ingest：PDF 文本提取 + 页面渲染）
# ---------------------------------------------------------------------------

PDF_PATH = os.path.join(_ROOT, "项目", "架构与分工全景说明书.pdf")


def run_ingest_tests():
    def e1():
        pages = ingest_pdf(PDF_PATH, render=None)
        assert len(pages) >= 10, f"页数异常: {len(pages)}"
        _eq(pages[0].page, 1, "页码从 1 起")
        assert pages[0].has_text, "架构 PDF 应有文本层"
        assert any(p.text for p in pages)
    chk("E1 ingest_pdf：文本层逐页提取（页码锚点）", e1)

    def e2():
        with tempfile.TemporaryDirectory() as td:
            pages = ingest_pdf(PDF_PATH, out_dir=td, render=[1])
            p1 = pages[0]
            assert p1.render_path, "第 1 页应渲染"
            assert os.path.exists(p1.render_path), "渲染文件应落盘"
            assert pages[1].render_path == "", "未指定页不渲染"
    chk("E2 ingest_pdf：指定页渲染 PNG（图像锚点）", e2)

    def e3():
        h = sha256_of(PDF_PATH)
        _eq(len(h), 64)
        assert all(c in "0123456789abcdef" for c in h)
    chk("E3 sha256_of：快照哈希", e3)


# ---------------------------------------------------------------------------
# F. 写回层（白名单执法 + params/thresholds 定点写回 + 证据台账）
# ---------------------------------------------------------------------------

PAGE_A2 = "报告期内，公司硅片业务成本中硅料占营业成本比重为 60.0%，较上年上升。"


def _mk_l1_copy(td, reset_keys=()):
    """L1 副本（所有写回测试都在副本上做——绝不碰真文件）。

    reset_keys：把指定参数重置为空（value=null / uncalibrated）——
    真文件随充入进度会不断有值，测试必须用**可控起点**，
    否则"首次写入"类断言会因真实数据已存在而误挂。
    """
    l1 = os.path.join(td, "L1")
    shutil.copytree(L1_ROOT, l1)
    runs = os.path.join(td, "runs")
    os.makedirs(runs)
    if reset_keys:
        from tools.l1_intake.apply import _locate, _newline_of
        p = os.path.join(l1, "params", "pv.yaml")
        with open(p, encoding="utf-8") as f:
            lines = f.read().splitlines(keepends=True)
        nl = _newline_of(lines)
        for key in reset_keys:
            path = key.split(".")[0].split(":")[0]
            head, _, name = key.partition(".")
            prefix, _, host = head.partition(":")
            seg = {"edge": "edges", "segment": "segments",
                   "loop": "loops"}[prefix]
            pth = [seg, host, name]
            indent = " " * (2 * len(pth))
            lines[_locate(lines, pth + ["value"])] = f"{indent}value: null{nl}"
            lines[_locate(lines, pth + ["status"])] = (
                f"{indent}status: uncalibrated{nl}")
            lines[_locate(lines, pth + ["evidence_ids"])] = (
                f"{indent}evidence_ids: []{nl}")
            lines[_locate(lines, pth + ["as_of"])] = f"{indent}as_of: null{nl}"
        with open(p, "w", encoding="utf-8", newline="") as f:
            f.write("".join(lines))
    return l1, runs


def run_apply_tests():
    def f1():
        # 白名单：chains / glossary / 越界一律拒绝；params / thresholds 放行
        for bad in ["chains/pv.yaml", "ontology/glossary.yaml",
                    "../outside.yaml", "runs/x.yaml", "config/other.yaml"]:
            try:
                check_writable(os.path.join(L1_ROOT, *bad.split("/")), L1_ROOT)
                raise AssertionError(f"应拒绝: {bad}")
            except ApplyError:
                pass
        _eq(check_writable(os.path.join(L1_ROOT, "params", "pv.yaml"), L1_ROOT),
            "params")
        _eq(check_writable(
            os.path.join(L1_ROOT, "config", "thresholds.yaml"), L1_ROOT),
            "config")
    chk("F1 白名单执法：params/config 放行；chains/glossary/越界拒绝", f1)

    def f2():
        # params 定点写回端到端（L1 副本 + 重置目标参数为可控起点）
        with tempfile.TemporaryDirectory() as td:
            l1, runs = _mk_l1_copy(
                td, reset_keys=("edge:seg_polysilicon->seg_wafer.cost_share",))
            cq2 = ChainQuery(l1)
            allow2 = load_glossary_allowset(
                os.path.join(l1, "ontology", "glossary.yaml"))
            c = cand(source=SourceRef(
                file="annual_a.pdf", sha256=SHA_A, page=47,
                quote="硅料占营业成本比重为 55.2%", source_level="B"))
            r = validate_candidate(c, page_text=PAGE_A, cq=cq2, allowset=allow2)
            vs = adjudicate([r])
            _eq(vs[0].action, VerdictAction.AUTO_CALIBRATED)
            res = apply_verdicts(vs, l1_root=l1, chain_id="pv", runs_dir=runs)
            _eq(len(res.applied), 1, "一条写入")
            assert res.ok, res.errors

            with open(os.path.join(l1, "params", "pv.yaml"),
                      encoding="utf-8") as f:
                raw = f.read()
            assert "value: 0.552" in raw, "值写入"
            assert "status: calibrated" in raw
            assert "evidence_ids: [E001]" in raw
            assert 'as_of: "2025-12-31"' in raw
            assert "method 字段说明" in raw, "注释保留（文件未被重写）"

            cq3 = ChainQuery(l1)
            rec = cq3.get_param("edge:seg_polysilicon->seg_wafer.cost_share")
            _eq(rec.status.value, "calibrated")
            _approx(rec.value, 0.552)
            _eq(rec.evidence_ids, ("E001",))
            rec2 = cq3.get_param(
                "edge:seg_polysilicon->seg_wafer.pass_through")
            # 同组其他参数未被本次写回改动（用其原始状态做断言——
            # 真文件状态随充入进度漂移，测试不硬编码"uncalibrated"）
            rec2_before = ChainQuery(L1_ROOT).get_param(
                "edge:seg_polysilicon->seg_wafer.pass_through")
            _eq(rec2.status.value, rec2_before.status.value,
                "同组其他参数未动")

            assert os.path.exists(os.path.join(runs, "evidence_ledger.csv"))
            assert os.path.exists(os.path.join(
                runs, res.run_id, "applied_log.jsonl"))
            assert os.path.exists(os.path.join(
                runs, "backups", res.run_id, "pv.yaml"))
    chk("F2 params 定点写回：四字段 + 注释保留 + 重载 + 台账/审计/备份", f2)

    def f3():
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "ledger.csv")
            led = EvidenceLedger(p)
            s1 = SourceRef(file="a.pdf", sha256="a" * 64, page=1,
                           quote="q1", source_level="B")
            _eq(led.register(s1), "E001")
            _eq(led.register(s1), "E001", "同证据去重复用")
            s2 = SourceRef(file="b.pdf", sha256="b" * 64, page=2,
                           quote="q2", source_level="B")
            _eq(led.register(s2), "E002")
            led.flush()
            led2 = EvidenceLedger(p)
            _eq(led2.register(s2), "E002", "重开台账延续去重")
            s3 = SourceRef(file="c.pdf", sha256="c" * 64, page=3,
                           quote="q3", source_level="C")
            _eq(led2.register(s3), "E003", "编号延续")
    chk("F3 证据台账：E 号分配 / 去重 / 重开延续", f3)

    def f4():
        # 口径不一致 → skip（不自动改 caliber）
        with tempfile.TemporaryDirectory() as td:
            l1, runs = _mk_l1_copy(
                td, reset_keys=("edge:seg_polysilicon->seg_wafer.cost_share",))
            cq2 = ChainQuery(l1)
            allow2 = load_glossary_allowset(
                os.path.join(l1, "ontology", "glossary.yaml"))
            c = cand(caliber="现金成本口径（测试）", source=SourceRef(
                file="annual_a.pdf", sha256=SHA_A, page=47,
                quote="硅料占营业成本比重为 55.2%", source_level="B"))
            r = validate_candidate(c, page_text=PAGE_A, cq=cq2, allowset=allow2)
            _eq(r.ok, True, "口径门通过（命中词条）")
            res = apply_verdicts(adjudicate([r]), l1_root=l1,
                                 chain_id="pv", runs_dir=runs)
            _eq(len(res.applied), 0, "不写")
            _eq(len(res.skipped), 1, "进 skip")
            assert "口径不一致" in res.skipped[0]["reason"]
            with open(os.path.join(l1, "params", "pv.yaml"),
                      encoding="utf-8") as f:
                assert "value: 0.552" not in f.read(), "目标条目未动"
    chk("F4 口径不一致 → skip（不自动改 caliber）", f4)

    def f5():
        # thresholds 定点写回（两级 + 三级路径）
        with tempfile.TemporaryDirectory() as td:
            l1, runs = _mk_l1_copy(td)
            tp = os.path.join(l1, "config", "thresholds.yaml")
            out = apply_threshold_value(
                thresholds_path=tp, l1_root=l1,
                key_path=["bargaining_power", "cr_high"],
                fields={"value": 0.65}, runs_dir=runs)
            assert out["applied"], out
            with open(tp, encoding="utf-8") as f:
                raw = f.read()
            data = yaml.safe_load(raw)
            _approx(data["bargaining_power"]["cr_high"]["value"], 0.65)
            _approx(data["bargaining_power"]["cr_mid"]["value"], 0.40,
                    msg="其余条目未动")
            assert "阈值与权重" in raw, "注释保留"

            apply_threshold_value(
                thresholds_path=tp, l1_root=l1,
                key_path=["shock_transform", "certainty_map", "enforced"],
                fields={"width_multiplier": 1.2}, runs_dir=runs)
            with open(tp, encoding="utf-8") as f:
                data = yaml.safe_load(f)
            _approx(data["shock_transform"]["certainty_map"]["enforced"]
                    ["width_multiplier"], 1.2)
            _approx(data["shock_transform"]["certainty_map"]["announced"]
                    ["width_multiplier"], 2.0, msg="深层其余未动")
    chk("F5 thresholds 定点写回：两级/三级路径 + 注释保留", f5)

    def f6():
        # 覆盖保护：已 calibrated + 新值不同 → skip 转人工
        with tempfile.TemporaryDirectory() as td:
            l1, runs = _mk_l1_copy(
                td, reset_keys=("edge:seg_polysilicon->seg_wafer.cost_share",))
            cq2 = ChainQuery(l1)
            allow2 = load_glossary_allowset(
                os.path.join(l1, "ontology", "glossary.yaml"))

            def run_once(value, raw_pct, quote, page):
                c = cand(value=value, value_raw=raw_pct, source=SourceRef(
                    file="annual_a.pdf", sha256=SHA_A, page=47,
                    quote=quote, source_level="B"))
                r = validate_candidate(c, page_text=page, cq=cq2,
                                       allowset=allow2)
                return apply_verdicts(adjudicate([r]), l1_root=l1,
                                      chain_id="pv", runs_dir=runs)

            res1 = run_once(0.552, "55.2%", "硅料占营业成本比重为 55.2%",
                            PAGE_A)
            _eq(len(res1.applied), 1, "首次写入")
            res2 = run_once(0.60, "60.0%", "硅料占营业成本比重为 60.0%",
                            PAGE_A2)
            _eq(len(res2.applied), 0, "覆盖被保护")
            _eq(len(res2.skipped), 1)
            assert "覆盖需人工确认" in res2.skipped[0]["reason"]
            with open(os.path.join(l1, "params", "pv.yaml"),
                      encoding="utf-8") as f:
                assert "value: 0.552" in f.read(), "原值保留"
    chk("F6 覆盖保护：已 calibrated 新值不同 → skip 转人工", f6)


# ---------------------------------------------------------------------------
# G. 抽取层（extract）与 CLI 组装件
# ---------------------------------------------------------------------------

def run_extract_tests():
    from L4.client import MockLLMClient, PromptRegistry  # noqa: PLC0415
    from tools.l1_intake.extract import (  # noqa: PLC0415
        build_targets,
        extract_from_page,
        prescreen_pages,
        register_extract_prompt,
    )
    from tools.l1_intake.ingest import PageContent  # noqa: PLC0415

    def g1():
        targets = build_targets(CQ)
        # 2026-09-29：企业层财务参数（firm: 拼键）纳入目标集——29 + 3 = 32。
        # 充入器与查询器的参数面保持一致（新参数面=旧 29 + firms 3）。
        _eq(len(targets), 32, "32 条目标（29 链路参数 + 3 企业财务）")
        keys = {t.target_key for t in targets}
        assert "edge:seg_polysilicon->seg_wafer.cost_share" in keys
        assert any(k.startswith("firm:") for k in keys), "企业层参数应在目标集内"
        t = next(t for t in targets if t.target_key.endswith("silver_per_cell"))
        assert t.method, "method 指引存在"
        # 现值随校准进度变化：只校验字段可用（"null" 或数字字符串）
        assert t.current_value == "null" or float(t.current_value) >= 0
    chk("G1 build_targets：32 条目标（含 method 指引与现值）", g1)

    def g2():
        pages = [
            PageContent(source_file="a.pdf", page=1,
                        text="本期硅料成本占营业成本 55%。", has_text=True),
            PageContent(source_file="a.pdf", page=2,
                        text="公司注册地址位于四川省成都市。", has_text=True),
        ]
        hit = prescreen_pages(pages)
        _eq(len(hit), 1)
        _eq(hit[0].page, 1)
    chk("G2 预筛：关键词页命中 / 无关页过滤", g2)

    def g3():
        reg = PromptRegistry()
        register_extract_prompt(reg)
        register_extract_prompt(reg)  # idempotent：重复注册不炸
        fake = {"candidates": [
            {"target_key": "edge:seg_polysilicon->seg_wafer.cost_share",
             "value": 0.552, "value_raw": "55.2%",
             "caliber": "营业成本口径",
             "quote": "硅料占营业成本比重为 55.2%", "confidence": 0.9,
             "note": ""},
            {"target_key": "edge:no->such.key", "value": 1,
             "value_raw": "1", "caliber": "x", "quote": "y"},
            {"target_key": "edge:seg_polysilicon->seg_wafer.cost_share",
             "value": "bad"},
        ]}
        llm = MockLLMClient(reg, responses={"intake_extract": fake})
        page = PageContent(source_file="annual_a.pdf", page=47,
                           text=PAGE_A, has_text=True)
        cands, bad = extract_from_page(
            page, build_targets(CQ), llm, source_file="annual_a.pdf",
            sha256=SHA_A, source_level="B", as_of="2025-12-31")
        _eq(len(cands), 1, "只留合法一条")
        _eq(bad, 2, "幻觉键 + 坏条目被丢弃")
        c = cands[0]
        _eq(c.source.page, 47)
        _eq(c.source.kind, "text")
        _eq(c.as_of, "2025-12-31")
        r = validate_candidate(c, page_text=PAGE_A, cq=CQ, allowset=ALLOW)
        assert r.ok, [g.detail for g in r.failed]
    chk("G3 extract_from_page：解析 / 幻觉键丢弃 / 直通五门", g3)

    def g4():
        reg = PromptRegistry()
        register_extract_prompt(reg)
        fake = {"candidates": [
            {"target_key": "segment:seg_polysilicon.cr5", "value": 0.68,
             "value_raw": "68%", "caliber": "集中度口径",
             "quote": "前五家企业合计占比约 68%", "confidence": 0.8,
             "note": ""}]}
        llm = MockLLMClient(reg, responses={"intake_extract": fake})
        page = PageContent(source_file="scan.pdf", page=12, text="",
                           render_path="render/scan.p012.png",
                           has_text=False)
        cands, _ = extract_from_page(
            page, build_targets(CQ), llm, source_file="scan.pdf",
            sha256="d" * 64, source_level="B", as_of="2025-12-31",
            kind="vision")
        c = cands[0]
        _eq(c.source.kind, "vision")
        _eq(c.source.render_path, "render/scan.p012.png")
    chk("G4 vision 通道：kind 与 render_path 正确落袋", g4)

    def g5():
        from tools.l1_intake.cli import _guess_as_of  # noqa: PLC0415
        _eq(_guess_as_of("通威股份_2025年年度报告.pdf"), "2025-12-31")
        assert _guess_as_of("研报.pdf").endswith("-12-31")
    chk("G5 CLI 组装件：as_of 推断", g5)


# ---------------------------------------------------------------------------
# C. 端到端小样
# ---------------------------------------------------------------------------

def run_e2e_demo() -> list:
    fake = cand(source=SourceRef(
        file="annual_a.pdf", sha256=SHA_A, page=47,
        quote="公司硅料成本占比 66.6%", source_level="B"))
    caliber_miss = cand(caliber="成本占比口径", extractor_confidence=0.4)
    pct_style = cand(value=55.2, extractor_confidence=0.3)

    cands = [cand(), cand_b(), cand_cr5(), fake, caliber_miss, pct_style]
    reports = [
        validate_candidate(c, page_text=PAGES[c.source.file], cq=CQ, allowset=ALLOW)
        for c in cands
    ]
    verdicts = adjudicate(reports)

    def c1():
        by = group_by_action(verdicts)
        _eq(len(by.get("auto_calibrated", [])), 1, "组1 合并为一条")
        _eq(len(by.get("auto_prior", [])), 1)
        _eq(len(by.get("reject", [])), 1)
        _eq(len(by.get("exception", [])), 2)
        _eq(len(verdicts), 5, "6 条候选 → 5 条裁决")
    chk("C1 端到端：6 候选 → 1 校准 + 1 先验 + 1 拒收 + 2 异常", c1)
    return verdicts


def print_demo(verdicts):
    labels = {
        "auto_calibrated": "自动入库 · calibrated ",
        "auto_prior": "自动入库 · prior      ",
        "exception": "异常队列 · 人裁        ",
        "reject": "拒收                   ",
    }
    print("\n------ 端到端小样：裁决清单 ------\n")
    by = group_by_action(verdicts)
    for key in ("auto_calibrated", "auto_prior", "exception", "reject"):
        for vd in by.get(key, []):
            val = vd.agreed_value if vd.agreed_value is not None else vd.candidate.value
            print(f"[{labels[key]}] {vd.candidate.target_key} = {val}")
            print(f"    {vd.note}\n")


def main():
    run_gate_tests()
    run_unit_gate_tests()
    run_cn_number_tests()
    run_derivation_tests()
    run_manual_tests()
    run_review_tests()
    run_token_budget_tests()
    run_redirect_trap_tests()
    run_adjudicate_tests()
    run_multimodal_tests()
    run_ingest_tests()
    run_apply_tests()
    run_extract_tests()
    verdicts = run_e2e_demo()
    print_demo(verdicts)

    n_pass = sum(1 for s, _ in results if s == "PASS")
    for s, name in results:
        print(f"[{s}] {name}")
    total = len(results)
    print(f"\n================ {n_pass}/{total} PASS ================")
    return 0 if n_pass == total else 1


if __name__ == "__main__":
    sys.exit(main())

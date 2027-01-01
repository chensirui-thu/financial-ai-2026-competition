# -*- coding: utf-8 -*-
"""tests/test_report_quality_fixes.py — 报告四类质量问题修复的回归防线

对应 2026-09-29 用户逐条纠查（"报告不自然七成在展示层与默认值"）：

  P0-1 证据锚点定点化——每条论断只挂它自己的证据（撤销 ev_all 滥挂）
       ① 单条 Claim 锚点数 ≤ 3（除路径/环类结构条目为空）；
       ② 不存在"某章节所有 Claim 都挂同一串 ≥6 个证据"的滥挂模式；
       ③ 传导路径/反馈环条目不再挂无关证据（如"替代反噬环挂银耗"）；
  P0-2 PDF 附录——编号动态连续 / 列宽防竖排 / 附录走 display 格式化 /
       证据表含摘录列；
  P0-3 章节复读——素材按章切片（每章 payload 只含本章键）+ 第 1 章
       不复述结论（结论独占封面）；
  P0-4 企业层——第五章有代表企业条目（方向 + 财务稳健 + 证据锚点），
       方向语义与冲击方向一致（震中企业取 direction，非路径末端 sign）。

运行：venv\\Scripts\\python tests\\test_report_quality_fixes.py（exit 0 = 全过）
"""
import os
import re
import sys
import tempfile
from datetime import date, datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "项目"))

from L0.event import EventCard, EventNumber  # noqa: E402
from L0.enums import Certainty, Reversibility  # noqa: E402
from L4.client import MockLLMClient  # noqa: E402
from L5.base import Context, Pipeline  # noqa: E402
from L5.prompts_builtin import build_builtin_registry  # noqa: E402
from L5 import (  # noqa: E402
    s0_event_parse, s1_shock_quantify, s2_chain_locate, s3_evidence,
    s4_conduction, s5_quantify, s6_validate, s7_report,
)
from L6 import s6_final_check  # noqa: E402
from ledger_corpus import LedgerCorpus  # noqa: E402

PV_L1 = os.path.join(ROOT, "项目", "L1")

results = []


def chk(name, fn):
    try:
        fn()
        results.append(("PASS", name))
    except Exception as e:
        import traceback
        results.append(("FAIL", f"{name}: {type(e).__name__}: {str(e)[:160]}"))
        print("      TRACE:", traceback.format_exc().splitlines()[-3].strip())


_STEPS = [("S0", s0_event_parse.run), ("S1", s1_shock_quantify.run),
          ("S2", s2_chain_locate.run), ("S3", s3_evidence.run),
          ("S4", s4_conduction.run), ("S5", s5_quantify.run),
          ("S6", s6_validate.run), ("S7", s7_report.run)]


def run_pipe(title="八家硅料龙头签署反内卷倡议书，承诺售价不低于完全成本",
             target="seg_polysilicon", direction=None):
    lc = LedgerCorpus.default(ROOT, l1_root=PV_L1)
    assert lc is not None
    card = EventCard(
        id="EV001", title=title, event_type="政策发布", description=title,
        occurred_at=date(2026, 7, 1), announced_at=date(2026, 6, 25),
        domain="pv", scope="全国", certainty=Certainty.ANNOUNCED,
        reversibility=Reversibility.MID, source_ids=["E026"],
        key_numbers=[EventNumber(label="幅度", value=8.0, unit="%",
                                 caliber="not_applicable", evidence_id="E026")])
    tmp = tempfile.mkdtemp(prefix="rq_")
    deps = {
        "l1_root": PV_L1, "event_card": card, "corpus": lc,
        "target_segment": target, "terminus_segment": "seg_station",
        "generated_at": datetime(2026, 9, 29, 22, 0),
        "trace_path": os.path.join(tmp, "t.jsonl"),
        "validators": s6_final_check.as_validator_deps(PV_L1),
    }
    if direction is not None:
        deps["shock_direction"] = direction
    pipe = Pipeline(_STEPS, now=datetime(2026, 9, 29, 22, 0))
    ctx = Context(domain="pv")
    ctx, failed = pipe.run(ctx, MockLLMClient(build_builtin_registry()), deps)
    assert failed is None, f"管道失败于 {failed}"
    return ctx


# ======================================================================
# P0-1 证据锚点定点化
# ======================================================================

def t_no_evidence_stuffing():
    """无"人人有份"式滥挂：单条 ≤3 个锚点；不存在 ≥6 个的多证据条目。"""
    ctx = run_pipe()
    over = []
    for ch in ctx.report.chapters:
        for cl in ch.claims:
            if len(cl.evidence_ids) > 3:
                over.append((ch.no, cl.id, len(cl.evidence_ids), cl.text[:40]))
    assert not over, f"仍有 ≥4 锚点的条目（滥挂）: {over[:3]}"


def t_structure_claims_have_own_or_none():
    """结构推演条目（路径/环/企业无溯源时）不挂无关证据。"""
    ctx = run_pipe()
    # 反馈环的 evidence_ids 应为空（拓扑推演，无独立语料证据）
    for lo in ctx.feedback_loops:
        assert lo.evidence_ids == [], \
            f"反馈环 {lo.id} 仍挂着证据 {lo.evidence_ids}（应为空）"
    # 传导路径同理
    for cp in ctx.conduction_paths:
        assert cp.evidence_ids == [], \
            f"传导路径 {cp.id} 仍挂着证据 {cp.evidence_ids}（应为空）"


def t_evidence_anchor_relevance():
    """锚点相关性：测算条目只挂参数溯源证据（或空），不含事件来源充数。"""
    ctx = run_pipe()
    ev_by_id = {e.id: e for e in ctx.evidences}
    # Q 条目：只允许其参数证据并集
    for ch in ctx.report.chapters:
        for cl in ch.claims:
            if cl.method_ref and cl.method_ref.startswith("skill:pass_through"):
                allowed = set()
                for qr in ctx.quant_results:
                    if qr.id in cl.method_ref:
                        for pu in qr.params_used:
                            allowed.update(pu.evidence_ids)
                assert set(cl.evidence_ids) <= allowed, \
                    f"{cl.id} 挂了参数证据之外的锚点: {cl.evidence_ids} ⊄ {allowed}"


# ======================================================================
# P0-2 PDF 附录
# ======================================================================

def t_pdf_dynamic_numbering_and_columns():
    from L7 import pdf_renderer
    import pypdf
    ctx = run_pipe()
    tmp = tempfile.mkdtemp(prefix="rqpdf_")
    out = os.path.join(tmp, "r.pdf")
    pdf_renderer.render_pdf(ctx.report_bundle, out)
    text = "".join((p.extract_text() or "") for p in pypdf.PdfReader(out).pages)
    nos = re.findall(r"附表([一二三四五六七八九十])", text)
    assert nos == list("一二三四五六七八九十")[:len(nos)], \
        f"附表编号跳号: {nos}"
    assert "原文摘录" in text
    # 无浮点噪声（附录与正文同套格式化）
    assert not re.search(r"\d\.\d{10,}", text), "附录残留浮点噪声"


def t_pdf_evidence_column_not_crushed():
    """证据表 E-id 列不得被压成逐字竖排（E/0/1/6）。"""
    from L7 import pdf_renderer
    import pypdf
    ctx = run_pipe()
    tmp = tempfile.mkdtemp(prefix="rqpdf2_")
    out = os.path.join(tmp, "r.pdf")
    pdf_renderer.render_pdf(ctx.report_bundle, out)
    text = "".join((p.extract_text() or "") for p in pypdf.PdfReader(out).pages)
    # 台账号连续（E016 等）应完整出现；逐字竖排会拆成单字符行
    assert "E026" in text, "E-id 未完整出现（疑似列宽压扁）"


# ======================================================================
# P0-3 章节复读
# ======================================================================

def t_material_sliced_by_chapter():
    """素材按章切片：每章 payload 只含本章键，不给他章素材。"""
    from L5.s7_report import _material_for_chapter
    mat = {"event": {"title": "x"}, "shock": "s", "paths": ["p"],
           "conduction": ["c"], "loops": ["l"], "quant": ["q"],
           "refusals": "无", "counters": ["cv"], "failed": [],
           "n_evidences": 3, "n_gaps": 0, "target": "多晶硅",
           "blocked_points": [], "firms": ["f"]}
    p2 = _material_for_chapter(mat, 2)
    assert "paths" in p2 and "quant" not in p2 and "firms" not in p2
    p4 = _material_for_chapter(mat, 4)
    assert "quant" in p4 and "loops" not in p4 and "counters" not in p4
    p5 = _material_for_chapter(mat, 5)
    assert "firms" in p5 and "quant" not in p5
    for no in range(2, 9):
        p = _material_for_chapter(mat, no)
        assert "event" in p and p["chapter_no"] == no


def t_chapter1_no_conclusion_repeat():
    """第 1 章不复述结论（结论独占封面）。"""
    ctx = run_pipe()
    ch1 = ctx.report.chapters[0]
    assert len(ch1.claims) == 1, f"第 1 章应仅事件陈述，得到 {len(ch1.claims)} 条"
    txt = ch1.claims[0].text
    assert "事件：" in txt
    concl = ctx.report.overall_conclusion
    if concl:
        # 结论首句不应原样出现在第 1 章（去重生效）
        head = concl[:24]
        assert head not in txt, "第 1 章仍在复述结论段"


# ======================================================================
# P0-4 企业层
# ======================================================================

def t_firm_impacts_generated():
    """第五章有代表企业条目（方向 + 财务稳健 + 证据锚点）。"""
    ctx = run_pipe()
    assert len(ctx.firm_impacts) >= 2, \
        f"企业条目应 ≥2 家（L1 已配置 3 家），得到 {len(ctx.firm_impacts)}"
    names = [fi["firm_name"] for fi in ctx.firm_impacts]
    assert "大全能源" in names and "通威股份" in names, names
    # 财务稳健初判（有年报数据的企业）
    scored = [fi for fi in ctx.firm_impacts if fi["alr"] is not None]
    assert scored, "应有企业完成财务稳健初判"
    for fi in scored:
        assert fi["endurance_zh"] in ("稳健", "中性", "偏弱"), fi
        assert fi["evidence_ids"], f"{fi['firm_name']} 缺证据锚点"
    # 第五章报告条目（每条企业一行）
    ch5 = next(ch for ch in ctx.report.chapters if ch.no == 5)
    firms_claims = [cl for cl in ch5.claims
                    if cl.method_ref and cl.method_ref.startswith("S4:firm_impact")]
    assert len(firms_claims) >= 2, "第五章应有企业级条目"
    # 机器 id 不入正文（展示层替换为中文名）
    for cl in firms_claims:
        assert "seg_" not in cl.text, f"企业条目残留机器 id: {cl.text[:60]}"


def t_firm_direction_semantics():
    """方向语义：震中企业取冲击 direction（非路径末端 sign）。

    反内卷（对多晶硅利好）：
      - 大全能源（纯多晶硅）→ 利好
      - 隆基绿能（下游硅片/组件）→ 利空（成本承压）
    这是"有受益必有受损"守恒的体现。
    """
    ctx = run_pipe()
    by_name = {fi["firm_name"]: fi for fi in ctx.firm_impacts}
    assert by_name["大全能源"]["net_sign_zh"] == "利好", by_name["大全能源"]
    assert by_name["隆基绿能"]["net_sign_zh"] == "利空", by_name["隆基绿能"]


def t_firm_endurance_grading():
    """财务稳健分档与负债率一致（低杠杆→稳健；高杠杆→非稳健）。"""
    ctx = run_pipe()
    by_name = {fi["firm_name"]: fi for fi in ctx.firm_impacts}
    daqo = by_name["大全能源"]
    assert daqo["alr"] == 0.0862 and daqo["endurance_zh"] == "稳健"
    tw = by_name["通威股份"]
    assert tw["alr"] == 0.7263 and tw["endurance_zh"] != "稳健", tw


# ======================================================================
# 集成：八步全链仍绿
# ======================================================================

def t_pipeline_still_green():
    ctx = run_pipe()
    assert ctx.report_bundle is not None
    assert len(ctx.report.chapters) == 8
    # L6 全量审计零违规（引用闭包在三处收缩后仍成立）
    from L6 import assertions
    v = assertions.audit_all(ctx.report_bundle)
    assert v == [], v


# ======================================================================
# P0-5 传导与环的定性解释（2026-09-30 用户："不能只画俩箭头"）
# ======================================================================

def t_path_has_mechanism_text():
    """传导路径条目须含"传导机制"解释（不是只有箭头串）。"""
    ctx = run_pipe()
    ch3 = next(ch for ch in ctx.report.chapters if ch.no == 3)
    path_claims = [cl for cl in ch3.claims
                   if cl.method_ref and cl.method_ref.startswith("S4:CP")]
    assert path_claims, "第 3 章应有路径条目"
    for cl in path_claims:
        assert "传导机制" in cl.text, f"路径条目缺机制解释: {cl.text[:60]}"
        # 解释须点明链条两端（上游/下游对应关系），而非只罗列环节
        assert ("下游" in cl.text and "承压" in cl.text) or \
            ("下游" in cl.text and "改善" in cl.text) or \
            "不确定" in cl.text, cl.text[:80]


def t_loop_has_mechanism_text():
    """反馈环条目须含结构落点+机理+观察信号（不是只有箭头串）。"""
    ctx = run_pipe()
    ch3 = next(ch for ch in ctx.report.chapters if ch.no == 3)
    loop_claims = [cl for cl in ch3.claims
                   if cl.method_ref and cl.method_ref.startswith("S4:FB")]
    assert len(loop_claims) == 3, f"三类反馈环应各一条，得到 {len(loop_claims)}"
    for cl in loop_claims:
        assert "结构落点" in cl.text, cl.text[:60]
        assert "机理" in cl.text, f"环条目缺机理: {cl.text[:60]}"
        assert "观察信号" in cl.text, f"环条目缺观察信号: {cl.text[:60]}"
    # 三类环的机理各不相同（不是同一段套话）
    mechs = [cl.text.split("机理：")[1][:30] for cl in loop_claims]
    assert len(set(mechs)) == 3, f"三类环机理文案重复: {mechs}"


def t_loop_mechanism_declarative():
    """环机理文案声明式外置（可审查、可改），且与 L3 判据同源。"""
    from L5.s4_conduction import _LOOP_MECHANISM, _LOOP_ANCHOR_NOTE
    from L0.enums import FeedbackType
    for t in FeedbackType:
        assert t in _LOOP_MECHANISM, f"缺 {t.value} 的机理文案"
        assert t in _LOOP_ANCHOR_NOTE, f"缺 {t.value} 的落点说明"
        assert len(_LOOP_MECHANISM[t]) > 40, "机理文案过短（不足以解释）"
    # 与 L3 判据清单同源：三类环均在 L3 有判据定义
    from L3.feedback_loop import _LOOP_CRITERIA
    for t in FeedbackType:
        assert t in _LOOP_CRITERIA, f"L3 缺 {t.value} 判据"


def t_quantitative_discipline_kept():
    """定性解释不越界：参数未校准时仍如实声明"定量不给"。"""
    ctx = run_pipe()
    ch3 = next(ch for ch in ctx.report.chapters if ch.no == 3)
    loop_claims = [cl for cl in ch3.claims
                   if cl.method_ref and cl.method_ref.startswith("S4:FB")]
    for cl in loop_claims:
        assert "尚未校准" in cl.text or "校准" in cl.text, \
            "环条目须保留校准状态声明（定性给足、定量不硬给）"


# ======================================================================
# P2-9/10/11 展示层打磨（2026-09-30 用户第二轮清单）
# ======================================================================

_MACHINE_JARGON = [
    "命中规则", "price_up", "supply_contraction", "price_support_policy",
    "Skill 纯函数", "来源偏弱", "未校准（无值）", "+00:00",
]


def t_no_machine_jargon_in_report():
    """P2-9：报告不得含机器话术（规则 id / 内部机制名 / UTC 裸串）。"""
    ctx = run_pipe()
    from L5.display import DisplayNamer
    from L2.chain_query import ChainQuery
    from L7 import renderer
    namer = DisplayNamer(ChainQuery(PV_L1))
    md = renderer.render_markdown(ctx.report_bundle, namer=namer)
    hits = [k for k in _MACHINE_JARGON if k in md]
    assert not hits, f"报告残留机器话术: {hits}"
    # 生成时间用读者友好格式（含时区标注、非 ISO 裸串）
    assert "UTC" in md, "生成时间应标注时区"


def t_no_nested_parentheses():
    """P2-9：无嵌套括号串（"（先验值（未校准）·无证据溯源）"）。"""
    ctx = run_pipe()
    for ch in ctx.report.chapters:
        for cl in ch.claims:
            t = cl.text
            # 检测 形如 （…（…）…） 的同一层嵌套（简化：中括号内再出现左括号）
            depth = 0
            for chx in t:
                if chx in "（(":
                    depth += 1
                    assert depth <= 1, f"嵌套括号: {t[:80]}"
                elif chx in "）)":
                    depth = max(0, depth - 1)


def t_pdf_has_confidence_labels():
    """P2-10：PDF 与 MD 一致——补置信度标注（此前 PDF 全丢）。"""
    from L7 import pdf_renderer
    import pypdf
    ctx = run_pipe()
    tmp = tempfile.mkdtemp(prefix="rqp2_")
    out = os.path.join(tmp, "r.pdf")
    pdf_renderer.render_pdf(ctx.report_bundle, out)
    text = "".join((p.extract_text() or "") for p in pypdf.PdfReader(out).pages)
    assert "置信度" in text, "PDF 缺置信度标注（与 MD 不一致）"


def t_chapter3_three_dimensions():
    """P2-10：第 3 章路径条目须含三维（方向/时间/层级）。"""
    ctx = run_pipe()
    ch3 = next(ch for ch in ctx.report.chapters if ch.no == 3)
    paths = [cl for cl in ch3.claims
             if cl.method_ref and cl.method_ref.startswith("S4:CP")]
    assert paths
    for cl in paths:
        for dim in ("方向维", "时间维", "层级维"):
            assert dim in cl.text, f"缺 {dim}: {cl.text[:70]}"


def t_chapter7_natural_language():
    """P2-10：第 7 章校验声明用自然语言（不再是"校验状态：未通过 0 项"）。"""
    ctx = run_pipe()
    ch7 = next(ch for ch in ctx.report.chapters if ch.no == 7)
    joined = " ".join(cl.text for cl in ch7.claims)
    assert "校验状态：" not in joined, "仍是系统日志口吻"
    assert "内部校验" in joined, "应有自然语言的校验声明"


def t_conduction_matrix_filled():
    """P2-11：ReportBundle.conduction 非空（图表数据源；此前恒空）。"""
    ctx = run_pipe()
    b = ctx.report_bundle
    assert b.conduction, "conduction 仍为空——图表无数据源"
    m = b.conduction[0]
    assert m.paths, "矩阵缺路径"
    assert m.shock_id.startswith("SH")
    # 双写一致（L0 契约已校验，这里再确认一次语义）
    assert set(m.block_points) == {p.id for p in m.paths if p.is_blocked}


def t_charts_render():
    """P2-11：两张图可绘制（矢量、含中文），数据齐备时非 None。"""
    ctx = run_pipe()
    from L7 import pdf_renderer, charts
    pdf_renderer._register_fonts()
    from L5.display import DisplayNamer
    from L2.chain_query import ChainQuery
    namer = DisplayNamer(ChainQuery(PV_L1))
    d1 = charts.draw_chain_map(ctx.report_bundle, namer=namer)
    d2 = charts.draw_segment_bar(ctx.report_bundle, namer=namer)
    assert d1 is not None, "链路高亮图未绘制"
    assert d2 is not None, "逐段影响图未绘制"
    # 图内元素齐备（框/箭头/图例）
    assert len(d1.contents) >= 8, "链路图元素过少"


def t_charts_graceful_when_no_data():
    """P2-11：无数据时不空画（返回 None，由渲染层跳过）。"""
    from L7 import charts
    class _Empty:
        conduction = []
        quant_results = []
        shock_vectors = []
    assert charts.draw_chain_map(_Empty()) is None
    assert charts.draw_segment_bar(_Empty()) is None


chk("P0-1 无证据滥挂（单条 ≤3 锚点）", t_no_evidence_stuffing)
chk("P0-1 结构条目不挂无关证据", t_structure_claims_have_own_or_none)
chk("P0-1 锚点相关性（测算=参数溯源）", t_evidence_anchor_relevance)
chk("P0-2 PDF 编号动态连续+摘录列+无噪声", t_pdf_dynamic_numbering_and_columns)
chk("P0-2 证据列未被压扁", t_pdf_evidence_column_not_crushed)
chk("P0-3 素材按章切片", t_material_sliced_by_chapter)
chk("P0-3 第1章不复述结论", t_chapter1_no_conclusion_repeat)
chk("P0-4 企业条目生成（方向+耐力+锚点）", t_firm_impacts_generated)
chk("P0-4 方向语义（震中取 direction）", t_firm_direction_semantics)
chk("P0-4 财务稳健分档", t_firm_endurance_grading)
chk("集成 八步全链+L6 审计零违规", t_pipeline_still_green)
chk("P0-5 路径含传导机制解释", t_path_has_mechanism_text)
chk("P0-5 环含落点+机理+观察信号", t_loop_has_mechanism_text)
chk("P0-5 机理文案声明式外置（与L3同源）", t_loop_mechanism_declarative)
chk("P0-5 定性给足但定量不越界", t_quantitative_discipline_kept)
chk("P2-9 无机器话术泄露", t_no_machine_jargon_in_report)
chk("P2-9 无嵌套括号串", t_no_nested_parentheses)
chk("P2-10 PDF 补置信度标注", t_pdf_has_confidence_labels)
chk("P2-10 第3章三维齐备", t_chapter3_three_dimensions)
chk("P2-10 第7章自然语言", t_chapter7_natural_language)
chk("P2-11 conduction 矩阵非空", t_conduction_matrix_filled)
chk("P2-11 两张图可绘制", t_charts_render)
chk("P2-11 无数据不空画", t_charts_graceful_when_no_data)

fails = [n for s, n in results if s == "FAIL"]
for s, n in results:
    print(s, n)
print(f"TOTAL: {len(results)}  FAIL: {len(fails)}")
sys.exit(1 if fails else 0)

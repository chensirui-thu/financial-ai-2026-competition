# -*- coding: utf-8 -*-
"""tests/test_l7_pdf.py — L7 PDF 渲染测试（reportlab + 中文排版）

覆盖：
  render_pdf        生成有效 PDF（可被 pypdf 读回）+ 页数 ≥1 +
                    正文含八章标题/三标符号/核心结论/反方观点/附表
  内容完整性        数据缺口与未通过校验如实进 PDF（不许粉饰）
  字体降级          宋体缺失时降级黑体（不中断）
  CLI 集成          run_cli --out 落盘 report.pdf（若字体可用）

运行：venv\\Scripts\\python tests\\test_l7_pdf.py（exit 0 = 全过）
"""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "项目"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PV_L1 = os.path.join(ROOT, "项目", "L1")

results = []


def chk(name, fn):
    try:
        fn()
        results.append(("PASS", name))
    except Exception as e:
        import traceback
        results.append(("FAIL", f"{name}: {type(e).__name__}: {str(e)[:180]}"))
        print("      TRACE:", traceback.format_exc().splitlines()[-3].strip())


def build_bundle():
    """跑一条真管道拿 bundle（复用 L7 测试的装配思路）。"""
    from datetime import date, datetime
    from L0.event import EventCard, EventNumber
    from L0.enums import Certainty, Reversibility
    from L4.client import MockLLMClient
    from L5.base import Context, Pipeline
    from L5.prompts_builtin import build_builtin_registry
    from L6 import s6_final_check
    from L5 import (s0_event_parse, s1_shock_quantify, s2_chain_locate,
                    s3_evidence, s4_conduction, s5_quantify, s6_validate,
                    s7_report)

    class MC:
        def lookup(self, what):
            return {"source_type": "B", "source_title": "测试来源",
                    "locator": "t#1", "as_of": date(2026, 6, 30),
                    "caliber": "营业成本口径", "quote": "示例摘录"}

    card = EventCard(
        id="EV001", title="硅料反内卷倡议（PDF 测试）", event_type="政策发布",
        description="d", occurred_at=date(2026, 7, 1),
        announced_at=date(2026, 6, 25), domain="pv", scope="全国",
        certainty=Certainty.ANNOUNCED, reversibility=Reversibility.MID,
        source_ids=["E001"], key_numbers=[EventNumber(
            label="幅度", value=8.0, unit="%", caliber="not_applicable",
            evidence_id="E001")])
    steps = [("S0", s0_event_parse.run), ("S1", s1_shock_quantify.run),
             ("S2", s2_chain_locate.run), ("S3", s3_evidence.run),
             ("S4", s4_conduction.run), ("S5", s5_quantify.run),
             ("S6", s6_validate.run), ("S7", s7_report.run)]
    tmp = tempfile.mkdtemp(prefix="l7pdf_")
    deps = {
        "l1_root": PV_L1, "event_card": card,
        "target_segment": "seg_polysilicon",
        "terminus_segment": "seg_station", "corpus": MC(),
        "generated_at": datetime(2026, 9, 26, 12, 0),
        "trace_path": os.path.join(tmp, "trace.jsonl"),
        "validators": s6_final_check.as_validator_deps(PV_L1),
    }
    pipe = Pipeline(steps, now=datetime(2026, 9, 26, 12, 0))
    ctx = Context(domain="pv")
    ctx, failed = pipe.run(ctx, MockLLMClient(build_builtin_registry()), deps)
    assert failed is None and ctx.report_bundle is not None
    return ctx, tmp


def t_render_pdf_basic():
    from L7.pdf_renderer import render_pdf
    import pypdf
    ctx, tmp = build_bundle()
    out = os.path.join(tmp, "r.pdf")
    path = render_pdf(ctx.report_bundle, out)
    assert os.path.isfile(path) and os.path.getsize(path) > 1000
    r = pypdf.PdfReader(path)
    assert len(r.pages) >= 1
    text = "".join((p.extract_text() or "") for p in r.pages)
    # 八章标题全在
    for t in ["事件摘要与核心结论", "冲击定位与图谱视图", "三维传导路径",
              "量化测算", "企业影响评估", "反方观点与风险",
              "适用边界声明", "证据清单与数据缺口"]:
        assert t in text, f"PDF 缺章节: {t}"
    # 三标符号与证据锚点
    assert "■" in text
    assert "[E001]" in text
    # 核心结论块
    assert "核心结论" in text
    shutil.rmtree(tmp, ignore_errors=True)


def t_pdf_honest_disclosure():
    """如实渲染：未通过校验项进 PDF（不许粉饰）。

    注意 bundle 在管道跑完时已冻结——改 ctx.failed_checks 不影响它
    （2026-09-26 修正：原写法先构造后改 ctx，bundle 里并无该项）。
    正确做法：用 model_copy 造一个带 failed_checks 的 bundle。
    """
    from L7.pdf_renderer import render_pdf
    import pypdf
    ctx, tmp = build_bundle()
    bundle2 = ctx.report_bundle.model_copy(update={
        "failed_checks": ["测试校验项：X 未通过（如实声明）"]})
    out = os.path.join(tmp, "r2.pdf")
    render_pdf(bundle2, out)
    text = "".join((p.extract_text() or "")
                   for p in pypdf.PdfReader(out).pages)
    assert "未通过校验" in text
    assert "测试校验项" in text, "具体失败项应进 PDF"
    shutil.rmtree(tmp, ignore_errors=True)


def t_pdf_tables_present():
    """附表：冲击向量明细 / 测算明细 / 未通过校验 / 证据清单。

    编号动态化（2026-09-29 用户纠查"跳号事故"）：编号按实际渲染顺序连续
    递增（空表不渲染则不占号）——断言"编号连续不跳号 + 各表内容齐备"，
    不再写死"附表四"。
    """
    from L7.pdf_renderer import render_pdf
    import pypdf
    import re
    ctx, tmp = build_bundle()
    out = os.path.join(tmp, "r3.pdf")
    render_pdf(ctx.report_bundle, out)
    text = "".join((p.extract_text() or "")
                   for p in pypdf.PdfReader(out).pages)
    nos = re.findall(r"附表([一二三四五六七八九十])", text)
    assert nos, "无任何附表"
    # 编号连续不跳号（一、二、三…）
    order = "一二三四五六七八九十"
    expected = list(order[:len(nos)])
    assert nos == expected, f"附表编号跳号/乱序: {nos}（应 {expected}）"
    assert "冲击向量" in text
    if ctx.quant_results:
        assert "量化测算明细" in text
    assert "证据清单" in text
    assert "原文摘录" in text, "证据表应含摘录列（同文件同页条目靠它区分）"
    shutil.rmtree(tmp, ignore_errors=True)


def t_font_fallback_no_crash():
    """字体降级：宋体缺失时降级黑体（不崩、不中断）。

    注意 reportlab 同名重复注册会静默复用缓存——必须先清注册表
    再让降级分支真正执行（否则测的是缓存而非降级逻辑）。
    """
    from L7 import pdf_renderer
    from reportlab.pdfbase import pdfmetrics

    orig_isfile = os.path.isfile

    def fake_isfile(p):
        if str(p).lower().endswith("simsun.ttc"):
            return False
        return orig_isfile(p)

    saved = dict(pdfmetrics._fonts)  # 快照字体注册表
    pdf_renderer._registered = False
    pdf_renderer._FONT_BODY = "PDFSong"
    os.path.isfile = fake_isfile
    try:
        pdfmetrics._fonts.pop("PDFSong", None)   # 清缓存，降级分支才会执行
        pdf_renderer._register_fonts()
        assert pdf_renderer._FONT_BODY == pdf_renderer._FONT_TITLE, \
            "宋体缺失时应降级为黑体"
    finally:
        os.path.isfile = orig_isfile
        pdfmetrics._fonts.clear()
        pdfmetrics._fonts.update(saved)
        pdf_renderer._registered = False
        pdf_renderer._FONT_BODY = "PDFSong"
        pdf_renderer._register_fonts()  # 恢复真实注册


def t_cli_emits_pdf():
    """run_cli 落盘 report.pdf（字体可用时）。"""
    import run_cli
    tmp = tempfile.mkdtemp(prefix="l7pdf_cli_")
    out = os.path.join(tmp, "run")
    rc = run_cli.main([
        "--event-text", "PDF 集成测试事件",
        "--certainty", "announced",
        "--magnitude", "8",
        "--out", out, "--mock", "--demo-corpus",
    ])
    assert rc == 0
    pdf = os.path.join(out, "report.pdf")
    assert os.path.isfile(pdf), "report.pdf 未生成"
    import pypdf
    assert len(pypdf.PdfReader(pdf).pages) >= 1
    shutil.rmtree(tmp, ignore_errors=True)


chk("PDF 基本渲染（八章+三标+锚点）", t_render_pdf_basic)
chk("PDF 如实披露未通过校验", t_pdf_honest_disclosure)
chk("PDF 附表齐全", t_pdf_tables_present)
chk("字体降级链不崩", t_font_fallback_no_crash)
chk("CLI 落盘 report.pdf", t_cli_emits_pdf)

fails = [n for s, n in results if s == "FAIL"]
for s, n in results:
    print(s, n)
print(f"TOTAL: {len(results)}  FAIL: {len(fails)}")
sys.exit(1 if fails else 0)

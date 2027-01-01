# -*- coding: utf-8 -*-
"""tests/test_l7_renderer.py — L7 输出层测试（渲染 + CLI 端到端）

覆盖：
  render_markdown    八章标题/三标前缀/证据锚点/缺口如实列/未过校验段
  write_outputs      三件套落盘（md/json 可读回、json 可 model_validate 回）
  console_summary    状态行 + 统计行
  run_cli.main       真实端到端：Mock LLM + 真实 pv L1 → 退出码 0 +
                     report.md 含八章与"拒绝计算"如实声明

运行：venv\\Scripts\\python tests\\test_l7_renderer.py（exit 0 = 全过）
"""
import json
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
        results.append(("FAIL", f"{name}: {type(e).__name__}: {str(e)[:200]}"))


def build_bundle_fixture():
    """跑一条真管道拿 bundle（复用 L5 测试装配）。"""
    from datetime import date, datetime
    from L0.event import EventCard, EventNumber
    from L0.enums import Certainty, Reversibility
    from L4.client import MockLLMClient
    from L5.base import Context, Pipeline
    from L5.prompts_builtin import build_builtin_registry
    from L5 import (s0_event_parse, s1_shock_quantify, s2_chain_locate,
                    s3_evidence, s4_conduction, s5_quantify, s6_validate,
                    s7_report)
    from L6 import s6_final_check

    class MC:
        def lookup(self, what):
            return {"source_type": "B", "source_title": "s", "locator": "x#1",
                    "as_of": date(2026, 6, 30), "caliber": "营业成本口径"}

    card = EventCard(
        id="EV001", title="硅料反内卷倡议（测试）", event_type="政策发布",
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
    tmp = tempfile.mkdtemp(prefix="l7_fx_")
    deps = {
        "l1_root": PV_L1, "event_card": card,
        "target_segment": "seg_polysilicon",
        "terminus_segment": "seg_station", "corpus": MC(),
        "generated_at": datetime(2026, 9, 18, 12, 0),
        "trace_path": os.path.join(tmp, "trace.jsonl"),
        "validators": s6_final_check.as_validator_deps(PV_L1),
    }
    pipe = Pipeline(steps, now=datetime(2026, 9, 18, 12, 0))
    ctx = Context(domain="pv")
    ctx, failed = pipe.run(ctx, MockLLMClient(build_builtin_registry()), deps)
    assert failed is None and ctx.report_bundle is not None
    return ctx, pipe, tmp


def t_markdown_structure():
    from L7.renderer import render_markdown
    ctx, _, _ = build_bundle_fixture()
    md = render_markdown(ctx.report_bundle)
    # 八章标题全在
    for no, title in [(1, "事件摘要与核心结论"), (2, "冲击定位与图谱视图"),
                      (3, "三维传导路径"), (4, "量化测算"),
                      (5, "企业影响评估"), (6, "反方观点与风险"),
                      (7, "适用边界声明"), (8, "证据清单与数据缺口")]:
        assert f"## {no} {title}" in md, f"缺第{no}章"
    # 三标前缀 + 证据锚点
    assert "**[事实]**" in md and "**[推论]**" in md
    assert "[E001]" in md
    # 骨架级诚实声明
    assert "拒绝" in md or "未校准" in md  # S5 拒绝进报告
    assert "核心结论" in md


def t_write_outputs_roundtrip():
    from L7.renderer import write_outputs
    from L0.report import ReportBundle
    ctx, _, tmp = build_bundle_fixture()
    out = os.path.join(tmp, "out")
    paths = write_outputs(ctx.report_bundle, out)
    assert os.path.isfile(paths["markdown"])
    assert os.path.isfile(paths["bundle"])
    # JSON 可读回且能还原为合法 ReportBundle（L0 契约回验）
    with open(paths["bundle"], encoding="utf-8") as f:
        data = json.load(f)
    bundle2 = ReportBundle.model_validate(data)
    assert bundle2.report.event_id == ctx.report_bundle.report.event_id
    assert len(bundle2.report.chapters) == 8
    # Markdown 文件可读回
    md = open(paths["markdown"], encoding="utf-8").read()
    assert md.startswith("# ")
    shutil.rmtree(tmp, ignore_errors=True)


def t_console_summary():
    from L7.renderer import console_summary
    ctx, pipe, tmp = build_bundle_fixture()
    s = console_summary(ctx, pipe.trace_rows)
    for step in ("S0", "S3", "S5", "S7"):
        assert f"[{step}] PASS" in s
    assert "报告已生成" in s
    assert "拒绝" in s  # 统计行含拒绝数
    shutil.rmtree(tmp, ignore_errors=True)


def t_cli_end_to_end():
    """run_cli.main 真实跑：Mock + pv L1 + 演示语料 → 退出 0 + 三件套齐 + 如实声明。"""
    import run_cli
    tmp = tempfile.mkdtemp(prefix="l7_cli_")
    out = os.path.join(tmp, "run")
    rc = run_cli.main([
        "--event-text", "八家硅料龙头签署反内卷倡议书，承诺售价不低于完全成本",
        "--certainty", "announced",
        "--target", "硅料",
        "--magnitude", "8",
        "--out", out,
        "--mock",
        "--demo-corpus",
    ])
    assert rc == 0
    md = open(os.path.join(out, "report.md"), encoding="utf-8").read()
    assert "事件摘要与核心结论" in md
    assert "已公告" in md            # certainty 语义进边界
    bj = json.load(open(os.path.join(out, "bundle.json"), encoding="utf-8"))
    assert bj["report"]["event_id"] == "EV001"
    tr = open(os.path.join(out, "trace.jsonl"), encoding="utf-8").read().splitlines()
    assert len(tr) == 8
    shutil.rmtree(tmp, ignore_errors=True)


def t_cli_no_corpus_terminates():
    """无演示语料时的两条合法路径（2026-09-26 改造）。

    原实现假设"语料库未冻结 → S3 必然零命中终止"——前提是路径上存在
    待补参数（产生 ER 需求单）。数据全部充入后该前提消失（补数是目标
    不是常态），故改为不依赖数据状态的双路径断言：
      ① 参数齐全 → 无需检索补数，正常出报告（rc=0）；
      ② 存在缺口且语料零命中 → S3 如实终止（rc=1，trace 留证）。
    两种都合法；铁律"零证据禁进 S4"的确定性用例由 test_pipeline 的
    t_s3_zero_hits_failfast（mini 场景）继续覆盖。
    """
    import run_cli
    tmp = tempfile.mkdtemp(prefix="l7_cli2_")
    out = os.path.join(tmp, "run")
    rc = run_cli.main([
        "--event-text", "测试事件",
        "--certainty", "enforced",
        "--out", out, "--mock",
    ])
    assert rc in (0, 1), f"意外退出码 {rc}"
    # 无论哪条路径，trace 必须留证（可审计性底线）
    assert os.path.isfile(os.path.join(out, "trace.jsonl"))
    if rc == 0:
        # 参数齐全路径：报告三件套应齐备
        assert os.path.isfile(os.path.join(out, "report.md"))
    shutil.rmtree(tmp, ignore_errors=True)


def t_cli_certainty_required():
    """certainty 必选：缺参应直接报错（入口拦截倡议书误当强制标准）。"""
    import run_cli
    try:
        run_cli.main(["--event-text", "x"])
        raise AssertionError("缺 certainty 竟然跑了")
    except SystemExit as e:
        assert e.code != 0


chk("markdown 八章/三标/锚点/如实声明", t_markdown_structure)
chk("write_outputs 落盘+JSON 回验 L0", t_write_outputs_roundtrip)
chk("console_summary 状态与统计", t_console_summary)
chk("CLI 端到端（Mock+pv L1+演示语料）", t_cli_end_to_end)
chk("CLI 无语料双路径（rc=0/1 均合法）", t_cli_no_corpus_terminates)
chk("CLI certainty 必选拦截", t_cli_certainty_required)

fails = [n for s, n in results if s == "FAIL"]
for s, n in results:
    print(s, n)
print(f"TOTAL: {len(results)}  FAIL: {len(fails)}")
sys.exit(1 if fails else 0)

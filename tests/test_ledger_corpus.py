# -*- coding: utf-8 -*-
"""tests/test_ledger_corpus.py — 证据台账语料检索测试（2026-09-28 接通台账）

覆盖：
  A. 加载与索引      27 条台账加载、known_ids、describe
  B. resolve         按号取回（含元数据反查：caliber/as_of）、未编入号 → None
  C. lookup 精确键   ER 文本内嵌参数键 → used_for 精确匹配（多条取最新）；
                     未登记键 → None（不回退文本，防误引）
  D. lookup 锚点子串 "key:<子串>" → used_for 子串匹配
  E. lookup 文本短语 二字片段覆盖率打分；噪声查询必须拒绝（防误引）
  F. 元数据回退链    文件名日期解析（无参数反查时）
  G. S3 集成         台账语料跑管道 → 证据为真实来源、反方三条真证据、
                     参数溯源 E 号进清单、引用闭包合规

运行：venv\\Scripts\\python tests\\test_ledger_corpus.py（exit 0 = 全过）
"""
import os
import sys
import tempfile
from datetime import date, datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "项目"))

from ledger_corpus import LedgerCorpus, default_ledger_path  # noqa: E402

PV_L1 = os.path.join(ROOT, "项目", "L1")
LEDGER = default_ledger_path(ROOT)

results = []


def chk(name, fn):
    try:
        fn()
        results.append(("PASS", name))
    except Exception as e:
        import traceback
        results.append(("FAIL", f"{name}: {type(e).__name__}: {str(e)[:160]}"))
        print("      TRACE:", traceback.format_exc().splitlines()[-3].strip())


def build():
    return LedgerCorpus(LEDGER, l1_root=PV_L1,
                        snapshots_dir=os.path.join(ROOT, "数据充入", "snapshots"))


# ======================================================================
# A. 加载与索引
# ======================================================================

def t_load():
    lc = build()
    assert lc.count >= 27, f"台账条数 {lc.count} < 27（首期 27 条 + 后续追加）"
    ids = lc.known_ids()
    assert "E001" in ids and "E027" in ids
    assert "E999" not in ids
    assert str(lc.count) in lc.describe()


def t_default_missing():
    """台账缺失（临时目录）→ default() 返回 None（调用方走回退语料）。"""
    tmp = tempfile.mkdtemp(prefix="lc_none_")
    assert LedgerCorpus.default(tmp) is None


# ======================================================================
# B. resolve
# ======================================================================

def t_resolve_known():
    lc = build()
    h = lc.resolve("E001")
    assert h is not None
    assert h["source_title"] == "大全能源_2025年年度报告.pdf"
    assert h["source_type"] == "B"
    assert h["locator"] == "大全能源_2025年年度报告.pdf#42"
    assert "350" in h["quote"] or "产能" in h["quote"]
    # 元数据反查：caliber 来自 L1/params（词条前缀解析可用）
    assert h["caliber"].startswith("名义产能口径")
    assert isinstance(h["as_of"], date)


def t_resolve_unknown():
    lc = build()
    assert lc.resolve("E999") is None
    assert lc.resolve("") is None


def t_resolve_colon_filename():
    """历史数据里的前导全角冒号文件名应被清理（E009）。"""
    lc = build()
    h = lc.resolve("E009")
    assert h is not None
    assert not h["source_title"].startswith("："), h["source_title"]
    assert h["locator"].startswith("东海证券"), h["locator"]


# ======================================================================
# C. lookup 精确键
# ======================================================================

def t_lookup_exact_key():
    lc = build()
    h = lc.lookup("edge:seg_polysilicon->seg_wafer.cost_share 的取值（营业成本口径）")
    assert h is not None
    # 两条命中（E006/E016）取最新登记
    assert h["e_id"] == "E016", h["e_id"]
    assert h["caliber"] == "营业成本口径"


def t_lookup_key_no_fallback():
    """未登记键 → None（结构化锚定失败不回退文本，防把无关证据塞给参数）。"""
    lc = build()
    assert lc.lookup("edge:seg_xyz->seg_abc.cost_share 的取值") is None
    # 该边参数无溯源证据（prior_uncalibrated，evidence 为空）→ 也是 None
    assert lc.lookup("edge:seg_polysilicon->seg_wafer.pass_through 的取值") is None


# ======================================================================
# D. lookup 锚点子串
# ======================================================================

def t_lookup_anchor_substring():
    lc = build()
    h = lc.lookup("key:supply_backlash")
    assert h is not None and h["e_id"] == "E007"
    # 本链台账未把 demand/substitution 环参数登记入 used_for → 锚点无命中，
    # 由 S3 文本探针兜底（G1 集成验证）；锚点层不误引其它证据
    assert lc.lookup("key:demand_backlash") is None
    assert lc.lookup("key:no_such_anchor") is None


# ======================================================================
# E. lookup 文本短语（防误引是重点）
# ======================================================================

def t_lookup_text_hits():
    lc = build()
    cases = {
        "装机 需求 弹性": "E026",
        "建设周期 爬坡": "E003",
        "技术 路线 银耗": "E002",
    }
    for probe, eid in cases.items():
        h = lc.lookup(probe)
        assert h is not None and h["e_id"] == eid, \
            f"{probe!r} → {h and h['e_id']} ≠ {eid}"


def t_lookup_text_noise_rejected():
    """噪声查询必须拒绝：宁可返回 None（走缺口声明），绝不硬凑证据。"""
    lc = build()
    for probe in ("量子计算 芯片 估值", "白酒 消费 复苏", "半导体 设备 出货",
                  "银价", "房地产 政策 放松"):
        assert lc.lookup(probe) is None, f"{probe!r} 误引了"


# ======================================================================
# F. 元数据回退链
# ======================================================================

def t_as_of_priority():
    """时点链：证据级（文件名日期）优先；文件名无日期时回退参数声明。"""
    lc = build()
    h = lc.resolve("E016")   # 东吴证券_新能源月报2025年4月 → 2025-04-30
    assert h["as_of"] == date(2025, 4, 30), h["as_of"]
    h2 = lc.resolve("E005")  # ..._20241112 → 2024-11-12
    assert h2["as_of"] == date(2024, 11, 12), h2["as_of"]
    h3 = lc.resolve("E025")  # 索比咨询（文件名无日期）→ 参数声明 2026-09-26
    assert h3["as_of"] == date(2026, 9, 26), h3["as_of"]


def t_snapshot_path():
    lc = build()
    h = lc.resolve("E016")
    assert h["url_or_path"] is not None
    assert h["url_or_path"].endswith("东吴证券_新能源月报2025年4月_硅片成本拆分.pdf")


# ======================================================================
# G. S3 集成（台账语料跑管道）
# ======================================================================

def t_s3_integration_with_ledger():
    from L0.event import EventCard, EventNumber
    from L0.enums import Certainty, Reversibility
    from L4.client import MockLLMClient
    from L5.base import Context, Pipeline
    from L5.prompts_builtin import build_builtin_registry
    from L5 import (s0_event_parse, s1_shock_quantify, s2_chain_locate,
                    s3_evidence, s4_conduction, s5_quantify, s6_validate,
                    s7_report)
    from L6 import s6_final_check

    lc = build()
    card = EventCard(
        id="EV001", title="八家硅料龙头签署反内卷倡议书", event_type="政策发布",
        description="d", occurred_at=date(2026, 7, 1),
        announced_at=date(2026, 6, 25), domain="pv", scope="全国",
        certainty=Certainty.ANNOUNCED, reversibility=Reversibility.MID,
        source_ids=["E026"],
        key_numbers=[EventNumber(label="幅度", value=8.0, unit="%",
                                 caliber="not_applicable", evidence_id="E026")])
    steps = [("S0", s0_event_parse.run), ("S1", s1_shock_quantify.run),
             ("S2", s2_chain_locate.run), ("S3", s3_evidence.run),
             ("S4", s4_conduction.run), ("S5", s5_quantify.run),
             ("S6", s6_validate.run), ("S7", s7_report.run)]
    tmp = tempfile.mkdtemp(prefix="lc_int_")
    deps = {
        "l1_root": PV_L1, "event_card": card, "corpus": lc,
        "target_segment": "seg_polysilicon", "terminus_segment": "seg_station",
        "generated_at": datetime(2026, 9, 28, 12, 0),
        "trace_path": os.path.join(tmp, "t.jsonl"),
        "validators": s6_final_check.as_validator_deps(PV_L1),
    }
    pipe = Pipeline(steps, now=datetime(2026, 9, 28, 12, 0))
    ctx = Context(domain="pv")
    ctx, failed = pipe.run(ctx, MockLLMClient(build_builtin_registry()), deps)
    assert failed is None
    assert ctx.report_bundle is not None

    # 1) 证据为真实来源（含台账号），而非"演示占位"
    titles = [e.source_title for e in ctx.evidences]
    assert not any("演示占位" in t for t in titles), titles
    assert any("东吴证券" in t for t in titles), titles
    assert any("国联期货" in t for t in titles), titles
    # 2) 事件来源 E026 解析为真条目（非占位）
    e026 = [e for e in ctx.evidences if e.id == "E026"]
    assert e026 and "反内卷" in e026[0].source_title, e026

    # 3) 反方三条：全部真实证据、open、进清单
    assert len(ctx.counter_views) == 3, ctx.counter_views
    ev_ids = {e.id for e in ctx.evidences}
    for cv in ctx.counter_views:
        assert cv.disposition == "open"
        assert cv.evidence_ids and cv.evidence_ids[0] in ev_ids

    # 4) 参数溯源：测算参数的 E 号在清单内（引用闭包）
    for qr in ctx.quant_results:
        for pu in qr.params_used:
            for eid in pu.evidence_ids:
                assert eid in ev_ids, f"{pu.param_key} 的 {eid} 不在清单"

    # 5) L6 全量审计零违规
    from L6 import assertions
    v = assertions.audit_all(ctx.report_bundle)
    assert v == [], v


def t_s3_event_source_placeholder():
    """事件来源未编入语料 → 诚实占位（不伪造来源、不静默丢弃）。"""
    from L0.event import EventCard
    from L0.enums import Certainty, Reversibility
    from L4.client import MockLLMClient
    from L5.base import Context, StepResult
    from L5.prompts_builtin import build_builtin_registry
    from L5 import s3_evidence

    lc = build()
    ctx = Context(domain="pv")
    ctx.event_card = EventCard(
        id="EV001", title="t", event_type="政策发布", description="d",
        occurred_at=date(2026, 7, 1), announced_at=date(2026, 6, 25),
        domain="pv", scope="全国", certainty=Certainty.ANNOUNCED,
        reversibility=Reversibility.MID, source_ids=["E998"])
    ctx.located_paths = []
    res = s3_evidence.run(ctx, MockLLMClient(build_builtin_registry()),
                          {"l1_root": PV_L1, "corpus": lc})
    assert res.ok
    ph = [e for e in ctx.evidences if e.id == "E998"]
    assert ph, "占位条目缺失"
    assert "未编入语料" in ph[0].source_title


chk("A1 台账加载与索引", t_load)
chk("A2 台账缺失时 default()=None", t_default_missing)
chk("B1 resolve 命中（含元数据反查）", t_resolve_known)
chk("B2 resolve 未知号 → None", t_resolve_unknown)
chk("B3 前导冒号文件名清理", t_resolve_colon_filename)
chk("C1 精确键命中（多条取最新）", t_lookup_exact_key)
chk("C2 未登记键不回退文本", t_lookup_key_no_fallback)
chk("D1 锚点子串匹配", t_lookup_anchor_substring)
chk("E1 文本短语命中三类探针", t_lookup_text_hits)
chk("E2 噪声查询拒绝（防误引）", t_lookup_text_noise_rejected)
chk("F1 时点链（证据级优先+参数回退）", t_as_of_priority)
chk("F2 快照路径解析", t_snapshot_path)
chk("G1 S3 集成：真实来源+反方+闭包", t_s3_integration_with_ledger)
chk("G2 事件来源诚实占位", t_s3_event_source_placeholder)

fails = [n for s, n in results if s == "FAIL"]
for s, n in results:
    print(s, n)
print(f"TOTAL: {len(results)}  FAIL: {len(fails)}")
sys.exit(1 if fails else 0)

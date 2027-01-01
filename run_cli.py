"""run_cli.py — 命令行入口：一条命令跑完整条管道

用法（Windows，在项目根目录）：

    venv\\Scripts\\python run_cli.py ^
      --event-text "2026年7月八家硅料龙头签署反内卷倡议书，承诺售价不低于完全成本" ^
      --domain pv --certainty announced --target 硅料 ^
      --out runs\\demo01

参数说明：
    --event-text  事件描述（自由文本；与 --event-file 二选一）
    --event-file  结构化事件卡 JSON（L0 EventCard 格式，测试/复现用）
    --domain      产业链域（对应 L1/chains/<domain>.yaml；默认 pv）
    --certainty   事件确定性三档【必选】：announced 已公告无强制力 /
                  effective 已生效 / enforced 强制执行
                  ——S1 区间宽度与 S7 边界声明由它决定，禁止默认
    --target      震中环节名或 id（如 硅料 / seg_polysilicon；缺省取链首）
    --terminus    链尾环节（缺省取拓扑声明序末位）
    --out         输出目录（默认 runs\\<时间戳>）
    --mock        强制 Mock LLM（默认：无 DEEPSEEK_API_KEY 环境变量即 Mock）
    --no-mock     强制真实 LLM（需 DEEPSEEK_API_KEY；openai 包须已装）

输出（--out 目录四件套）：
    report.md     八章 Markdown 报告（三标前缀 + [E001] 证据锚点）
    report.pdf    A4 正式排版 PDF（答辩/打印用；字体缺失时如实跳过）
    bundle.json   ReportBundle 完整快照（模块4 渲染 PDF/图表的数据源）
    trace.jsonl   每步一行：输入摘要 / LLM 调用 / 耗时 / 回退标记

语料装配（2026-09-28 接通证据台账）：
    默认读 数据充入/runs/evidence_ledger.csv（真实证据 E001-E027，
    带快照文件名+页码+原文摘录）——报告证据清单为真实来源；
    L1/corpus/<domain>/index.csv 存在时也可作为目录语料；
    --demo-corpus 用演示语料（命中带「演示占位」标识，仅管道演示用）。

设计纪律：
- 本文件是装配胶水，零业务逻辑：构造 EventCard → 组 deps → 跑
  Pipeline → L7 落盘；
- certainty 无默认值（三档必选）——把"倡议书当强制标准"的分析错误
  拦在入口；
- LLM 失败不阻塞（各状态有叙述兜底），报告照出（结构完整优先）。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, datetime, timezone

# 让 项目/ 包可导入（run_cli.py 位于仓库根，与 项目/ 平级）
_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
sys.path.insert(0, os.path.join(_HERE, "项目"))

from L0.enums import Certainty, Reversibility, ShockType  # noqa: E402
from L0.event import EventCard, EventNumber  # noqa: E402
from L4.client import LLMConfig, MockLLMClient, OpenAICompatClient  # noqa: E402
from L5.base import Context, Pipeline  # noqa: E402
from L5.prompts_builtin import build_builtin_registry  # noqa: E402
from L5 import (  # noqa: E402
    s0_event_parse, s1_shock_quantify, s2_chain_locate, s3_evidence,
    s4_conduction, s5_quantify, s6_validate, s7_report,
)
from L6 import s6_final_check  # noqa: E402
from L7 import renderer  # noqa: E402
from ledger_corpus import LedgerCorpus  # noqa: E402

L1_ROOT = os.path.join(_HERE, "项目", "L1")

#: 事件来源占位号（--evidence-id 未给时）：E9xx 保留段，台账序号远未到此，
#: 不会撞号；S3 对它做"未编入语料"的诚实占位渲染（不伪造来源）。
#: 想让事件引用真实来源时显式传 --evidence-id（台账号，如 E026）。
_EVENT_SOURCE_PLACEHOLDER = "E999"

_STEPS = [
    ("S0", s0_event_parse.run), ("S1", s1_shock_quantify.run),
    ("S2", s2_chain_locate.run), ("S3", s3_evidence.run),
    ("S4", s4_conduction.run), ("S5", s5_quantify.run),
    ("S6", s6_validate.run), ("S7", s7_report.run),
]


class _DirCorpus:
    """目录语料骨架（模块1 corpus_search 未就位前的占位实现）。

    规则：L1/corpus/<domain>/ 下存在 index.csv 即逐条供给命中
    （骨架期演示走通 S3 用）；否则零命中（S3 出口断言会拦）。
    模块1 就位后由 deps['corpus'] 替换——本类删除即可。
    """

    def __init__(self, l1_root: str, domain: str):
        self.index_path = os.path.join(l1_root, "corpus", domain, "index.csv")

    def lookup(self, what: str):
        if not os.path.isfile(self.index_path):
            return None
        # index.csv 存在即返回通用命中（骨架语义：语料库已冻结）
        return {
            "source_type": "B",
            "source_title": f"语料条目（匹配：{what[:20]}…）",
            "locator": "corpus_index#1",
            "as_of": date(2026, 6, 30),
            "caliber": "not_applicable",
            "quote": None,
        }


class _DemoCorpus:
    """演示语料（--demo-corpus）：任意查询必命中一条"占位证据"。

    用途：语料库未冻结时的管道演示（答辩视频/空管道验收）。
    诚实声明：命中条目标题带「演示占位」，报告读者可一眼识别
    这不是真实语料。生产运行禁止使用。
    """

    def lookup(self, what: str):
        return {
            "source_type": "B",
            "source_title": "【演示占位】通用语料命中（非真实证据）",
            "locator": "demo_corpus#1",
            "as_of": date(2026, 6, 30),
            "caliber": "not_applicable",
            "quote": None,
        }


def build_corpus(args: argparse.Namespace):
    """语料装配（优先级：显式演示 > 证据台账 > 目录骨架）。

    2026-09-28 接通台账：数据充入/runs/evidence_ledger.csv 里的真实证据
    （E001-E027，带快照文件名+页码+原文摘录）经 LedgerCorpus 接入 S3——
    报告证据清单从此是真实来源，不再全挂「演示占位」。
    返回 (corpus, 描述) 供启动 banner 显示透明度。
    """
    if args.demo_corpus:
        return _DemoCorpus(), "演示语料（--demo-corpus；命中带「演示占位」标识）"
    ledger = LedgerCorpus.default(_HERE, l1_root=L1_ROOT)
    if ledger is not None:
        return ledger, ledger.describe()
    return (_DirCorpus(L1_ROOT, args.domain),
            f"目录骨架（L1/corpus/{args.domain}/index.csv 未建）")


def build_card(args: argparse.Namespace) -> EventCard:
    """CLI 参数 → EventCard（结构化事件卡，S0 的输入）。

    事件来源纪律（2026-09-28）：不默认引用台账号（E001 在台账里是
    大全能源年报——把事件挂到无关来源上比占位更糟）；未显式给
    --evidence-id 时用占位号 E999，S3 渲染为"未编入语料"的诚实声明。
    """
    if args.event_file:
        with open(args.event_file, encoding="utf-8") as f:
            data = json.load(f)
        return EventCard(**data)

    source_id = args.evidence_id or _EVENT_SOURCE_PLACEHOLDER
    key_numbers = []
    if args.magnitude is not None:
        key_numbers.append(EventNumber(
            label="事件幅度（CLI 参数）", value=float(args.magnitude),
            unit=args.magnitude_unit or "%", caliber="not_applicable",
            evidence_id=source_id))
    return EventCard(
        id="EV001",
        title=(args.title or args.event_text[:40] or "未命名事件"),
        event_type=args.event_type or "政策发布",
        description=args.event_text,
        occurred_at=_parse_date(args.occurred_at) or date(2026, 7, 1),
        announced_at=_parse_date(args.announced_at) or date(2026, 6, 25),
        domain=args.domain,
        scope=args.scope or "全国",
        certainty=Certainty(args.certainty),
        reversibility=Reversibility(args.reversibility),
        source_ids=[source_id],
        key_numbers=key_numbers,
    )


def _parse_date(s: str | None) -> date | None:
    if not s:
        return None
    return date.fromisoformat(s)


def build_llm(args: argparse.Namespace):
    """Mock / 真实 LLM 的装配（演示安全网）。"""
    registry = build_builtin_registry()
    has_key = bool(os.environ.get("DEEPSEEK_API_KEY")
                   or os.environ.get("LLM_API_KEY"))
    use_mock = args.mock or (not args.no_mock and not has_key)
    if use_mock:
        return MockLLMClient(registry), "mock"
    cfg = LLMConfig.from_env()
    return OpenAICompatClient(cfg, registry), cfg.model


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description="产业链影响分析智能体（骨架管道）——输入事件，输出八章报告")
    p.add_argument("--event-text", default=None, help="事件描述文本")
    p.add_argument("--event-file", default=None, help="结构化事件卡 JSON 路径")
    p.add_argument("--domain", default="pv", help="产业链域（默认 pv）")
    p.add_argument("--certainty", required=True, choices=["announced", "effective", "enforced"],
                   help="事件确定性【必选，无默认】")
    p.add_argument("--title", default=None)
    p.add_argument("--event-type", default=None)
    p.add_argument("--occurred-at", default=None, help="ISO 日期（默认 2026-07-01）")
    p.add_argument("--announced-at", default=None, help="ISO 日期（默认 2026-06-25）")
    p.add_argument("--scope", default=None)
    p.add_argument("--reversibility", default="mid", choices=["high", "mid", "low"])
    p.add_argument("--target", default=None, help="震中环节名/id（默认链首）")
    p.add_argument("--terminus", default=None, help="链尾环节（默认拓扑末位）")
    p.add_argument("--magnitude", default=None, type=float,
                   help="事件幅度（%%；给出则进 key_numbers 触发 S1 量化分支）")
    p.add_argument("--magnitude-unit", default="%")
    p.add_argument("--shock-type", default=None,
                   choices=["price", "quantity", "cost"],
                   help="冲击类型【可选，缺省由事件文本语义推导】："
                        "price 价格 / quantity 数量 / cost 成本")
    p.add_argument("--shock-direction", default=None, type=int,
                   choices=[1, -1],
                   help="影响方向【可选，缺省由事件文本语义推导】："
                        "1=对震中环节利好 / -1=对震中环节利空"
                        "（注意：是对目标环节的影响，不是价格涨跌）")
    p.add_argument("--evidence-id", default=None,
                   help="事件来源证据号（缺省 E999 占位——S3 渲染为"
                        "「未编入语料」的诚实声明；引用真实来源时传台账号，"
                        "如 E026）")
    p.add_argument("--out", default=None, help="输出目录（默认 runs\\<时间戳>）")
    p.add_argument("--mock", action="store_true", help="强制 Mock LLM")
    p.add_argument("--no-mock", action="store_true", help="强制真实 LLM（需环境变量密钥）")
    p.add_argument("--demo-corpus", action="store_true",
                   help="演示语料（任意查询命中占位证据——语料库未冻结时的"
                        "管道演示用；命中条目带「演示占位」标识，生产禁用）")
    args = p.parse_args(argv)

    if not args.event_text and not args.event_file:
        p.error("必须提供 --event-text 或 --event-file 之一")

    out_dir = args.out or os.path.join("runs", datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S"))
    trace_path = os.path.join(out_dir, "trace.jsonl")
    now = datetime.now(timezone.utc).replace(microsecond=0)

    # ---- 装配 ----
    card = build_card(args)
    llm, llm_desc = build_llm(args)
    corpus, corpus_desc = build_corpus(args)

    deps = {
        "l1_root": L1_ROOT,
        "event_card": card,
        "corpus": corpus,
        "target_name": args.target,
        "terminus_segment": args.terminus,
        "thresholds": None,  # S1 内部从 l1_root 读
        "shock_type": (ShockType(args.shock_type) if args.shock_type else None),
        "shock_direction": args.shock_direction,  # None → 语义推导
        "generated_at": now,
        "trace_path": trace_path,
        "validators": s6_final_check.as_validator_deps(L1_ROOT),
    }
    if args.target:
        from L2.chain_query import ChainQuery
        cq = ChainQuery(L1_ROOT)
        resolved = cq.alias_resolve(args.target) or args.target
        deps["target_segment"] = resolved

    ctx = Context(raw_event_text=args.event_text or "", domain=args.domain)
    pipe = Pipeline(_STEPS, trace_path=trace_path, now=now)

    # ---- 跑管道 ----
    print(f"输入事件：{card.title}")
    print(f"确定性：{card.certainty.zh}｜LLM：{llm_desc}｜输出：{out_dir}")
    print(f"语料：{corpus_desc}")
    print("-" * 56)
    ctx, failed = pipe.run(ctx, llm, deps)

    # ---- 落盘与摘要 ----
    if ctx.report_bundle is not None:
        # 展示名解析器（附录中文名：环节 id → 中文、参数键 → 人话；
        # 2026-09-28：此前附录裸显 seg_polysilicon / edge:...param_key）
        namer = None
        try:
            from L2.chain_query import ChainQuery
            from L5.display import DisplayNamer
            namer = DisplayNamer(ChainQuery(L1_ROOT))
        except Exception:  # noqa: BLE001 —— 展示名属增强，缺失时保持机器值
            namer = None
        paths = renderer.write_outputs(ctx.report_bundle, out_dir, namer=namer)
        # PDF（2026-09-26 新增 --pdf）：正式排版产物（答辩/打印用）。
        # 渲染失败不阻塞主产物（report.md/bundle.json 已落盘）——
        # 如实警告原因（多为缺中文字体），退出码不受影响。
        pdf_path = None
        pdf_warn = ""
        try:
            from L7 import pdf_renderer
            pdf_path = pdf_renderer.render_pdf(
                ctx.report_bundle, os.path.join(out_dir, "report.pdf"),
                namer=namer)
        except Exception as e:  # noqa: BLE001
            pdf_warn = f"{type(e).__name__}: {str(e)[:120]}"
        print(renderer.console_summary(ctx, pipe.trace_rows))
        print("-" * 56)
        # ---- LLM 健康状况（观测性：失败不许静默）----
        n_ok = sum(1 for r in pipe.trace_rows
                   for c in r.get("llm_calls", []) if c.get("ok"))
        n_fail = sum(1 for r in pipe.trace_rows
                     for c in r.get("llm_calls", []) if not c.get("ok"))
        if llm_desc == "mock":
            print(f"LLM：Mock（{n_ok} 次调用，0 失败）")
        elif n_ok == 0 and n_fail == 0:
            print("LLM：无调用记录（各步均走兜底叙述？——不应发生，请检查 trace）")
        elif n_fail:
            first_err = next(
                (c.get("error") for r in pipe.trace_rows
                 for c in r.get("llm_calls", []) if not c.get("ok") and c.get("error")),
                "")
            print(f"LLM：{llm_desc}｜调用成功 {n_ok} 次，失败 {n_fail} 次"
                  f"（失败步骤已用兜底叙述）")
            print(f"  首个失败原因：{first_err[:120]}")
        else:
            print(f"LLM：{llm_desc}｜调用成功 {n_ok} 次，0 失败")
        print("-" * 56)
        print(f"report.md   → {paths['markdown']}")
        print(f"bundle.json → {paths['bundle']}")
        print(f"trace.jsonl → {trace_path}")
        if pdf_path:
            print(f"report.pdf  → {pdf_path}")
        elif pdf_warn:
            print(f"report.pdf  → 渲染失败（{pdf_warn}）——已跳过，不影响其他产物")
    else:
        print(renderer.console_summary(ctx, pipe.trace_rows))
        print("-" * 56)
        print(f"管道在 {failed} 终止：未产出报告（trace 已留证 → {trace_path}）")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

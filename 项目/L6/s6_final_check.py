"""L6/s6_final_check.py — 集中终审：六道判据（S6 消费）

《架构详解与提升版.md》S6 表格，六道校验与回退目标：

    校验项            检查什么                         失败退到
    历史类比一致性    结论与历史规律矛盾须解释差异      S4
    数据自洽性        多源数据冲突并列展示不选边        S3
    逻辑闭环          有受益必有受损，全链条共赢=可疑    S4
    反方证据吸收      反方观点是否被回应                S4
    口径一致性        测算中口径是否混用（查 ontology）  S5
    参数校准完备      关键系数是否仍 uncalibrated       S2

每道判据实现为 check_xxx(ctx) -> (ok: bool, note: str)：
- 只读 Context，不修改；
- 未通过不抛错——返回 (False, 说明)，由 S6 决定记 failed_checks
  还是发起回退（骨架策略：如实声明；正式版可按回退表跳步）；
- 口径一致性消费 L1 ontology 机器执法规则（caliber 前缀解析）。

as_validator_deps()：把六道判据装配成 L5 s6_validate 的挂接点格式
（analogy/consistency/closure 三个挂接点 + S6 自查两道），
L5 零改动即可消费本层。
"""

from __future__ import annotations

from typing import Any, Callable

from L0.enums import ClaimType, EvidenceLevel, ImpactSign, ParamStatus
from L3._base import caliber_prefix, load_glossary

__all__ = [
    "check_analogy_consistency",
    "check_data_consistency",
    "check_logic_closure",
    "check_counter_absorption",
    "check_caliber_consistency",
    "check_param_completeness",
    "as_validator_deps",
]


# ======================================================================
# 六道终审判据
# ======================================================================

def check_analogy_consistency(ctx: Any) -> tuple[bool, str]:
    """历史类比一致性：类比结论与主结论方向矛盾须显式解释。

    骨架规则：QuantResult.method=analogy 的结果方向若与主结论
    （第一章 inference 的 sign 提示）相反，且未在 limitations 中
    声明差异，则未通过。无类比测算时恒通过（未用类比不校验）。
    """
    analogy_results = [
        qr for qr in ctx.quant_results
        if getattr(qr, "method", None) is not None and qr.method.value == "analogy"
    ]
    if not analogy_results:
        return True, "本次未使用历史类比（恒过）"
    for qr in analogy_results:
        direction_words = {"利好", "上升", "正面"}
        opposed = {"利空", "下降", "负面"}
        text = (ctx.report.overall_conclusion if ctx.report else "") or ""
        # 粗粒度方向嗅探（骨架级；正式版读 Claim.sign 结构）
        has_pos = any(w in text for w in direction_words)
        has_neg = any(w in text for w in opposed)
        same_sign = (qr.result_low + qr.result_high) >= 0
        if (has_pos != same_sign) and not any("差异" in x for x in qr.limitations):
            return False, (
                f"类比测算 {qr.id} 与主结论方向矛盾且未在 limitations 声明"
                "差异（回退目标 S4）")
    return True, f"类比一致性核验通过（{len(analogy_results)} 项）"


def check_data_consistency(ctx: Any) -> tuple[bool, str]:
    """数据自洽性：多源数据冲突必须并列展示（不选边）。

    判定规则（2026-09-28 修正）：把 quote 里的数字替换为占位符得到
    "数字骨架"——**骨架相同（同一表述）、数值不同**才算冲突
    （如"占比38.2%" vs "占比36.1%"）。
    骨架不同（同一来源的成本表中硅片/电池/组件分拆行）不是冲突——
    修正前按"同来源+同口径出现多个 quote"误报，真实语料接入后该
    误报会高频触发（同一张成本表被拆成多条证据）。
    """
    import re as _re
    from collections import defaultdict

    def _skeleton(text: str) -> str:
        return _re.sub(r"[0-9]+(?:\.[0-9]+)?\s*%?", "¤", text)

    by_caliber: dict[str, dict[str, set]] = defaultdict(
        lambda: defaultdict(set))
    for ev in ctx.evidences:
        if ev.quote:
            by_caliber[caliber_prefix(ev.caliber)][
                _skeleton(ev.quote)].add(ev.quote)
    conflicts = [
        (cal, skel)
        for cal, by_skel in by_caliber.items()
        for skel, quotes in by_skel.items()
        if len(quotes) > 1
    ]
    if conflicts and not ctx.data_gaps:
        return False, (
            f"检测到 {len(conflicts)} 组同表述多值冲突且无缺口/分歧声明"
            "（冲突应并列展示不选边——回退目标 S3）")
    return True, "多源数据无冲突（或冲突已并列声明）"


def check_logic_closure(ctx: Any) -> tuple[bool, str]:
    """逻辑闭环：有受益必有受损——"全链条共赢"= 可疑。

    规则：传导路径中 positive 与 negative 并存为正常；
    全 positive（或全 negative 且有反馈环声称自我瓦解）需附解释。
    """
    if not ctx.conduction_paths:
        return True, "无传导路径（骨架场景恒过）"
    signs = {p.sign for p in ctx.conduction_paths}
    has_pos = ImpactSign.POSITIVE in signs
    has_neg = ImpactSign.NEGATIVE in signs
    if not ctx.feedback_loops and has_pos and not has_neg:
        return False, (
            "传导结论全为利好且无反馈环解释——'全链条共赢'可疑"
            "（守恒检验失败——回退目标 S4）")
    if not ctx.feedback_loops and has_neg and not has_pos:
        return False, (
            "传导结论全为利空且无对冲/受益环节说明（守恒检验失败——回退 S4）")
    return True, "受益/受损并存或已有反馈环解释（守恒通过）"


def check_counter_absorption(ctx: Any) -> tuple[bool, str]:
    """反方证据吸收：S3 采集的反方观点必须被回应（open 不算回应）。"""
    if not ctx.counter_views:
        return False, (
            "反方观点为零：强制采集项缺失（回退目标 S3——"
            "反方证据是'最能拉开分差的设计'）")
    open_views = [cv for cv in ctx.counter_views if cv.disposition == "open"]
    if len(open_views) == len(ctx.counter_views):
        return False, (
            f"全部 {len(open_views)} 条反方观点均为 open（未吸收也未驳回"
            "——'未回应不得输出'纪律）")
    return True, (
        f"反方观点 {len(ctx.counter_views)} 条，"
        f"已吸收/驳回 {len(ctx.counter_views) - len(open_views)} 条"
        + (f"，保留 open {len(open_views)} 条（并列展示）" if open_views else "")
    )


def check_caliber_consistency(
    ctx: Any,
    l1_root: str | None = None,
    param_calibers: dict[str, str] | None = None,
) -> tuple[bool, str]:
    """口径一致性：测算用过的参数口径可解析且不跨维度混用。

    消费 L1 ontology 机器执法规则（caliber 前缀必须命中词条）。
    口径来源（按优先级）：
    1. param_calibers: {param_key: caliber}——调用方从 ChainQuery 的
       ParamRecord 拿（真实管道口径的权威来源在 L1/params）；
    2. 无映射时降级恒过（没数据不误伤——与"缺数据降级不拒绝"同基调）。
    """
    if not ctx.quant_results:
        return True, "无测算（口径校验恒过）"
    if not param_calibers:
        return True, "未提供参数口径映射（降级恒过——正式管道由 S5 侧装配）"
    glossary = None
    if l1_root:
        glossary = load_glossary(l1_root)
    bad = []
    for qr in ctx.quant_results:
        for pu in qr.params_used:
            cal = param_calibers.get(pu.param_key)
            if cal is None:
                continue
            if glossary is not None:
                prefix = caliber_prefix(cal)
                if prefix != "not_applicable" and prefix not in glossary:
                    bad.append(f"{pu.param_key} 口径「{cal}」无法解析到词条")
    if bad:
        return False, f"口径执法未通过: {bad[:3]}（回退目标 S5）"
    return True, "测算参数口径均可解析（维度分工合法）"


def check_param_completeness(ctx: Any) -> tuple[bool, str]:
    """参数校准完备：S5 的参数类拒绝（无值/值域越界）为零才算过。

    语义（2026-09-25 修订）：拒绝只发生在"无值"（value=null / 缺条目）
    路径上——有拒绝记录说明关键系数仍缺数据（回退 S2 补数）；
    prior_uncalibrated（先验/弱源）不产生拒绝，从测算角度视为完备，
    其来源强度问题由报告披露与置信度承担。

    口径纪律（2026-09-28）："类型未接线"（数量/成本冲击的量化链未接）
    是模型能力边界、不是参数问题——不计入本项（否则会把"系统还没实现
    该链路"误报为"数据缺失"），由 L5 S6 的独立检查项如实声明。
    """
    param_kinds = (
        "参数无值", "值域越界",
    )
    n_bad = sum(
        1 for r in ctx.quant_refusals
        if (r.get("kind", "其他") if isinstance(r, dict) else "其他") in param_kinds
    )
    if n_bad:
        return False, (
            f"存在 {n_bad} 条参数类拒绝记录"
            "（参数校准完备未达标——回退目标 S2 补数据）")
    n_unwired = sum(
        1 for r in ctx.quant_refusals
        if (r.get("kind", "其他") if isinstance(r, dict) else "其他") == "类型未接线"
    )
    if n_unwired:
        return True, (
            f"参数校准完备（无参数类拒绝；另有 {n_unwired} 条类型未接线"
            "记录——模型能力边界，由接线检查项单独声明）")
    return True, "参数校准完备（无拒绝记录）"


# ======================================================================
# S6 挂接点适配（L5 s6_validate.py 消费）
# ======================================================================

def as_validator_deps(l1_root: str | None = None) -> dict[str, Callable]:
    """装配 L5 s6_validate 的挂接点：analogy / consistency / closure。

    L5 的挂接签名：fn(ctx) -> (ok, note)。三道判据已由 L5 内置的
    两道（参数完备/反方吸收）+ 本三道 = 五道；第六道（口径一致）
    由本函数以 'caliber' 键附加——L5 若未消费多余键不影响。
    口径判据的 param_calibers 映射由调用方（正式版 S5/S6 装配）提供；
    骨架期无映射 → 降级恒过（不误伤）。
    """
    return {
        "analogy": check_analogy_consistency,
        "consistency": check_data_consistency,
        "closure": check_logic_closure,
        # 额外可用（L5 骨架未消费，正式版接线）：
        "caliber": lambda ctx: check_caliber_consistency(ctx, l1_root),
        "counter_absorption": check_counter_absorption,
        "param_completeness": check_param_completeness,
    }

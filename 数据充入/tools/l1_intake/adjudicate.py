# -*- coding: utf-8 -*-
"""tools/l1_intake/adjudicate.py — 自动分级裁决（"自动优先，人只接例外"）

定位：validate 七门通过后的候选，由本模块按**确定性规则**自动分级，
直接产出 apply 可执行的 Verdict 清单；只有"机器判不了"的才进异常队列。
人的两个正式岗位：① 事前定规则（本模块阈值与证据级别政策）；
② 事后裁决异常队列（预计占比很小）。

分级规则（阈值经 AdjudicationPolicy 可覆盖）：

    全门通过 + 同键「可信级来源」（A/B）≥2 个且离散度 ≤ spread_max
        → AUTO_CALIBRATED（取中位数；行业分散性写入 note 留痕）
    全门通过 + 同键「可信级来源」恰 1 个
        → AUTO_CALIBRATED（单源 A/B 级：公告/年报/官方统计，审计性质）
    全门通过 + 仅 C 级来源（研报/媒体）
        → AUTO_PRIOR（写值标 prior_uncalibrated；状态标记如实透出，
          值照常进测算——"标记不拦路"，2026-09-25 起）
    同键可信来源冲突（离散度超限）
        → EXCEPTION（整组进异常队列，各值并列待裁）
    未过门：schema/key 失败，或 text 通道 backlink 失败，或 derivation 复算失败
        → REJECT（结构性错误 / 疑似幻觉 / 算错，不给翻案）
            仅 caliber/range/unit 失败，或 ocr/vision 通道 backlink 失败
        → EXCEPTION（新口径 / 单位写法 / OCR 噪声，人一眼裁决）
    vision 通道无文本参照（backlink SKIP）→ 分级封顶 AUTO_PRIOR
        （状态标记为"先验·未校准"待交叉验证升级；值照常进测算——

为什么 REJECT 与 EXCEPTION 要分开：REJECT 不给翻案（幻觉数字、算错的
算式重试也没用，先改 prompt）；EXCEPTION 是"可能对但机器判不了"，
是人唯一要碰的部分。

状态语义（2026-09-25 修订）：prior_uncalibrated = "来源偏弱、待补硬证据"
的**标记**，不再作为拒绝计算的理由——闸门只对准"没数据"（uncalibrated
= 无值 / 缺条目），不再对准"数据来源弱"。
"""
from __future__ import annotations

import statistics
from collections import defaultdict
from dataclasses import dataclass
from typing import Iterable

from .schemas import (
    GateStatus,
    SourceRef,
    ValidationReport,
    Verdict,
    VerdictAction,
)

__all__ = ["AdjudicationPolicy", "adjudicate", "group_by_action"]

#: 结构性失败门（命中即拒收，不走异常队列；backlink 按采集通道另判）
_HARD_GATES = {"schema", "key", "derivation"}


@dataclass(frozen=True)
class AdjudicationPolicy:
    """自动分级策略（人可调，改动即规则变更——留痕纪律同 config 阈值）。

    spread_max                多源离散度上限：(max-min)/median；超限判冲突
    single_source_trusted_levels  可单源直录（calibrated）的证据级别
    """

    spread_max: float = 0.30
    single_source_trusted_levels: tuple[str, ...] = ("A", "B")


def _blocked_verdict(report: ValidationReport) -> Verdict:
    """未过门候选的去向（多模态分档）：

    - schema / key / derivation 失败 → REJECT（结构性错误 / 算错，重试无用）；
    - backlink 失败：text 通道 → REJECT（疑似幻觉，不给翻案）；
      ocr / vision 通道 → EXCEPTION（也可能是 OCR 噪声 / 图像误读，
      人对着图像锚点一眼裁）；
    - caliber / range / unit 失败 → EXCEPTION（新口径 / 单位写法）。
    """
    fails = report.failed
    detail = "；".join(f"{g.gate}: {g.detail}" for g in fails)
    cid = report.candidate.cand_id
    bad = {g.gate for g in fails}
    kind = report.candidate.source.kind
    hard = bool(bad & _HARD_GATES) or ("backlink" in bad and kind == "text")
    if hard:
        return Verdict(
            report.candidate, VerdictAction.REJECT,
            f"拒收——{detail}", (cid,),
            sources=(report.candidate.source,),
        )
    return Verdict(
        report.candidate, VerdictAction.EXCEPTION,
        f"待裁决——{detail}", (cid,),
        sources=(report.candidate.source,),
    )


def _src_text(group: list[ValidationReport]) -> str:
    parts = []
    for r in group:
        c = r.candidate
        page = f" p{ c.source.page }" if c.source.page else ""
        parts.append(f"{c.source.file}{page}({c.source.source_level})={c.value}")
    return "、".join(parts)


def _sources_of(group: list[ValidationReport]) -> tuple[SourceRef, ...]:
    """组内全部来源锚点（文件+页+摘录去重）——apply 登记证据台账用；
    多源一致组的所有来源都要进台账（这是"多源交叉"的留痕）。"""
    seen: set[tuple] = set()
    out: list[SourceRef] = []
    for r in group:
        s = r.candidate.source
        k = (s.file, s.page, s.quote)
        if k not in seen:
            seen.add(k)
            out.append(s)
    return tuple(out)


def _group_verdict(
    group: list[ValidationReport], policy: AdjudicationPolicy
) -> Verdict:
    """对"同一 target_key 的全部通过候选"做一次组级裁决。"""
    ids = tuple(r.candidate.cand_id for r in group)
    src_txt = _src_text(group)

    trusted = [
        r for r in group
        if r.candidate.source.source_level in policy.single_source_trusted_levels
    ]
    trusted_files = {r.candidate.source.file for r in trusted}

    # ---- 可信级多源：一致性/冲突判定 ----
    if len(trusted_files) >= 2:
        vals = [r.candidate.value for r in trusted]
        med = float(statistics.median(vals))
        spread = (max(vals) - min(vals)) / abs(med) if med else float("inf")
        lead = max(trusted, key=lambda r: r.candidate.extractor_confidence)
        if spread <= policy.spread_max:
            return Verdict(
                lead.candidate, VerdictAction.AUTO_CALIBRATED,
                f"{len(trusted_files)} 个可信来源一致（离散 {spread:.1%}，取中位）"
                f"：{src_txt}",
                ids, med, "calibrated",
                sources=_sources_of(group),
            )
        return Verdict(
            lead.candidate, VerdictAction.EXCEPTION,
            f"{len(trusted_files)} 个可信来源冲突（离散 {spread:.1%}，超 "
            f"{policy.spread_max:.0%} 上限）：{src_txt}",
            ids, None, None,
            sources=_sources_of(group),
        )

    # ---- 可信级单源：直录 ----
    if len(trusted_files) == 1:
        best = max(trusted, key=lambda r: r.candidate.extractor_confidence)
        extra = "（另有 C 级来源附注）" if len(group) > len(trusted) else ""
        return Verdict(
            best.candidate, VerdictAction.AUTO_CALIBRATED,
            f"单源 {best.candidate.source.source_level} 级（审计/官方性质）"
            f"{extra}：{src_txt}",
            ids, best.candidate.value, "calibrated",
            sources=_sources_of(group),
        )

    # ---- 仅 C 级（研报/媒体）：写值标先验（值照常进测算） ----
    best = max(group, key=lambda r: r.candidate.extractor_confidence)
    n = len({r.candidate.source.file for r in group})
    return Verdict(
        best.candidate, VerdictAction.AUTO_PRIOR,
        f"仅 C 级弱源（{n} 个文件）支撑，标记 prior_uncalibrated"
        f"（待 A/B 级验证升级）：{src_txt}",
        ids, best.candidate.value, "prior_uncalibrated",
        sources=_sources_of(group),
    )


def _apply_vision_cap(v: Verdict, group: list[ValidationReport]) -> Verdict:
    """vision 通道封顶：无文本参照（backlink SKIP）的直读数据不得自动
    calibrated——降级 prior_uncalibrated（状态标记待交叉验证升级；
    值照常进测算——"标记不拦路"，2026-09-25 起）。"""
    if v.action is not VerdictAction.AUTO_CALIBRATED:
        return v
    lead = next(
        (r for r in group if r.candidate.cand_id == v.candidate.cand_id), None
    )
    if lead is None:
        return v
    bl = lead.gate("backlink")
    if (
        lead.candidate.source.kind == "vision"
        and bl is not None
        and bl.status is GateStatus.SKIP
    ):
        return Verdict(
            v.candidate, VerdictAction.AUTO_PRIOR,
            v.note + "｜vision 无文本参照（backlink SKIP）→ 封顶 prior_uncalibrated",
            v.cand_ids, v.agreed_value, "prior_uncalibrated",
            sources=v.sources,
        )
    return v


def adjudicate(
    reports: Iterable[ValidationReport],
    policy: AdjudicationPolicy | None = None,
) -> list[Verdict]:
    """输入全部候选的校验报告，输出 apply 可执行的裁决清单。

    输出顺序：按输入顺序；同键通过组只出一条（组内代表=自评置信度最高者）。
    """
    policy = policy or AdjudicationPolicy()
    reports = list(reports)

    by_key: dict[str, list[ValidationReport]] = defaultdict(list)
    for r in reports:
        if r.ok:
            by_key[r.candidate.target_key].append(r)

    out: list[Verdict] = []
    handled: set[str] = set()
    for r in reports:
        cid = r.candidate.cand_id
        if not r.ok:
            if cid not in handled:
                out.append(_blocked_verdict(r))
                handled.add(cid)
            continue
        if cid in handled:
            continue
        group = by_key[r.candidate.target_key]
        out.append(_apply_vision_cap(_group_verdict(group, policy), group))
        handled.update(x.candidate.cand_id for x in group)
    return out


def group_by_action(verdicts: Iterable[Verdict]) -> dict[str, list[Verdict]]:
    """按动作分组（CLI 汇总 / 测试断言用）。"""
    d: dict[str, list[Verdict]] = defaultdict(list)
    for v in verdicts:
        d[v.action.value].append(v)
    return dict(d)

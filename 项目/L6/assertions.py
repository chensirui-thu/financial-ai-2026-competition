"""L6/assertions.py — 分布式出口断言 + 报告合规审计

两类断言：
  A. 步骤出口断言（S0-S7，与 L5 各状态内联断言同规则、独立函数形态）
     ——状态调用它们做 fail-fast，规则本体集中在此（可枚举/可单测/
       模块3 可扩充）；
  B. 报告合规审计（audit_report / audit_all）——S7 出口的集中检查：
     三标纪律（fact 必带证据 / opinion 必存在第六章）、八章结构、
     反方非空（强制项）、缺口显式声明、证据引用闭包。

设计纪律：
- 断言函数纯只读（不修改输入），返回 (ok, violations) 而非抛错
  ——抛不抛错由调用方（状态机）决定：出口断言抛 StepError，
  审计断言记入 failed_checks；
- 证据引用闭包等结构性校验 L0 已做（ReportBundle 构造时），
  本层不重复——只做 L0 不做的**语义级**合规（三标纪律等）；
- 阈值零硬编码：报警线全部读 L1 config（数字留在声明式配置）。
"""

from __future__ import annotations

from typing import Any

from L0.enums import ClaimType
from L0.report import Report

__all__ = [
    "assert_event_card",
    "assert_evidences_nonempty",
    "assert_quant_guarded",
    "audit_report",
    "audit_all",
]


# ======================================================================
# A. 步骤出口断言（fail-fast 用）
# ======================================================================

def assert_event_card(card: Any) -> list[str]:
    """S0 出口：事件卡齐备且带来源。返回违规清单（空=通过）。"""
    v: list[str] = []
    if card is None:
        return ["事件卡缺失（S0 未产出）"]
    if not getattr(card, "source_ids", None):
        v.append("source_ids 为空：全链源头禁止零证据（L0 v1.1 纪律）")
    if getattr(card, "key_numbers", None):
        for kn in card.key_numbers:
            if not getattr(kn, "evidence_id", None):
                v.append(f"key_number「{kn.label}」缺 evidence_id（数字禁止无出处）")
    return v


def assert_evidences_nonempty(evidences: list, n_requests: int) -> list[str]:
    """S3 出口：有需求单却零证据 → 违规（零证据禁进 S4）。"""
    if n_requests > 0 and not evidences:
        return [
            f"evidences 为空但需求单有 {n_requests} 条："
            "语料零命中（检查语料冻结状态）——零证据禁止进入 S4"
        ]
    return []


def assert_quant_guarded(quant_results: list, refusals: list) -> list[str]:
    """S5 出口：测算/拒绝二选一留痕（空转 = 违规）。

    参数快照纪律（2026-09-25 修订，与 L2 _REQUIRE_ALLOWED 同步）：
    - 允许 calibrated / prior_uncalibrated 进测算（先验值有值即用，
      弱源可信度问题由报告披露与置信度降档承担——"标记不拦路"）；
    - **uncalibrated（无值）进测算 = 违规**（入口拦截被绕过的迹象）。
    """
    if not quant_results and not refusals:
        return ["既无测算结果也无拒绝记录：S5 空转（铁律未执法）"]
    v = []
    allowed = {"calibrated", "prior_uncalibrated"}
    for qr in quant_results:
        for pu in getattr(qr, "params_used", []):
            if pu.status.value not in allowed:
                v.append(
                    f"测算 {qr.id} 使用了无值参数 {pu.param_key}"
                    f"（status={pu.status.value}）——入口拦截被绕过？")
    return v


# ======================================================================
# B. 报告合规审计（S7 出口 / 模块3 自动化测试用）
# ======================================================================

def audit_report(report: Report) -> list[str]:
    """八章语义合规审计（结构校验 L0 已做，这里管语义纪律）。

    检查项：
    1. 三标纪律：fact 类 Claim 必带证据；inference 至少挂方法或结构引用；
    2. 反方观点非空（第六章强制——"最能拉开分差的设计"）；
    3. 数据缺口显式声明（第八章：有缺口必列、无缺口必声明"无"）；
    4. 关键结论（第一章 inference）有 A/B 级证据支撑（C 级独撑 = 违规）。
    """
    v: list[str] = []
    by_no = {c.no: c for c in report.chapters}

    # 1. 三标纪律（逐章扫 Claim）
    for ch in report.chapters:
        for cl in ch.claims:
            if cl.claim_type == ClaimType.FACT and not cl.evidence_ids:
                v.append(f"第{ch.no}章 {cl.id}：fact 类陈述无证据引用（不合规）")
            if cl.claim_type == ClaimType.INFERENCE and not (
                cl.method_ref or cl.evidence_ids
            ):
                v.append(
                    f"第{ch.no}章 {cl.id}：inference 既无方法引用也无证据"
                    "（退化为拍脑袋——不合规）")

    # 2. 反方观点（第六章强制非空）
    ch6 = by_no.get(6)
    if ch6 is not None and not ch6.counter_views:
        v.append("第六章反方观点为空（强制采集项——缺失即不合规）")

    # 3. 数据缺口声明（第八章）
    ch8 = by_no.get(8)
    if ch8 is not None:
        has_gap_text = any("缺口" in cl.text for cl in ch8.claims)
        if not ch8.data_gaps and not has_gap_text:
            v.append("第八章无数据缺口条目且未显式声明'无缺口'（必填二选一）")

    # 4. 第一章核心结论的证据级别
    ch1 = by_no.get(1)
    if ch1 is not None:
        for cl in ch1.claims:
            if cl.claim_type == ClaimType.INFERENCE and cl.evidence_ids:
                # 级别判定需要证据对象——审计在 bundle 层做（见 audit_all）
                pass
    return v


def audit_all(bundle: Any) -> list[str]:
    """ReportBundle 全量审计 = 结构（L0 已保证）+ 语义 + 证据级别闭环。

    增补检查（相对 audit_report）：
    - 第一章核心 inference 的证据至少一条达到 A/B 级
      （C 级研报独撑核心结论 = 证据完整性失分点，提前拦截）；
    - QuantResult.params_used 的 E-id 均在 evidences 清单中（快照引用闭包）。
    """
    v = audit_report(bundle.report)
    ev_by_id = {e.id: e for e in bundle.evidences}

    # 核心结论证据级别
    ch1 = next((c for c in bundle.report.chapters if c.no == 1), None)
    if ch1 is not None:
        for cl in ch1.claims:
            if cl.claim_type == ClaimType.INFERENCE and cl.evidence_ids:
                levels = []
                for eid in cl.evidence_ids:
                    ev = ev_by_id.get(eid)
                    if ev is not None:
                        levels.append(ev.source_type.value)
                if levels and not any(lv in ("A", "B") for lv in levels):
                    v.append(
                        f"第一章核心结论 {cl.id} 仅由 C 级证据支撑"
                        f"（{levels}）——关键结论需 A/B 级")

    # 参数快照引用闭包
    for qr in bundle.quant_results:
        for pu in qr.params_used:
            for eid in pu.evidence_ids:
                if eid not in ev_by_id:
                    v.append(
                        f"测算 {qr.id} 参数 {pu.param_key} 引用的证据 {eid}"
                        "不在 evidences 清单中")
    return v

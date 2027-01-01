"""L7/renderer.py — ReportBundle 渲染：report.md / bundle.json / 控制台摘要

架构定位（说明书 §2.8）：renderer 把结构化 ReportBundle 渲染成
Markdown/PDF/图表。本文件交付 Markdown + JSON 骨架版（PDF/图表
是模块4 的强化方向，消费同一 bundle.json）。

渲染纪律：
1. **零业务判断**：只做结构→文本的翻译；不生成新句子（narrative
   来自 LLM 的语言组织段，事实/结论来自 Claim 结构）；
2. 三标前缀 [事实]/[推论]/[观点] 与证据锚点 [E001] 直接由
   Claim.claim_type / evidence_ids 生成——L0 字段即排版素材；
3. 数据缺口与未通过校验**如实渲染**（第八章必列、第七章必含）——
   "如实声明"是这个系统的人设，渲染层不许粉饰；
4. 时间戳来自 bundle 自带字段（显式注入），渲染层不取当前时间。

输出物：
    render_markdown(bundle) -> str        八章 Markdown
    write_outputs(bundle, out_dir) -> dict 落盘三件套并返回路径
    console_summary(ctx, trace_rows) -> str 控制台摘要
"""

from __future__ import annotations

import json
import os
from typing import Any

from L0.enums import ClaimType
from L0.report import ReportBundle

__all__ = ["render_markdown", "write_outputs", "console_summary", "TRI_LABEL"]

#: 三标显示前缀（zh 展示名进报告；机器值仍在 JSON）
TRI_LABEL = {
    ClaimType.FACT: "事实",
    ClaimType.INFERENCE: "推论",
    ClaimType.OPINION: "观点",
}


def _claim_line(cl: Any) -> str:
    ev = " ".join(f"[{e}]" for e in cl.evidence_ids)
    label = TRI_LABEL.get(cl.claim_type, cl.claim_type.value)
    conf = f"（置信度：{cl.confidence.zh}）" if cl.confidence else ""
    return f"- **[{label}]** {cl.text} {ev}{conf}".rstrip()


def _fmt_range(lo: float, hi: float, unit: str) -> str:
    if lo == hi:
        return f"{lo}{unit}"
    return f"[{lo}, {hi}]{unit}"


def render_markdown(bundle: ReportBundle, namer: Any | None = None) -> str:
    """八章 Markdown（骨架版：结构完整，叙述以 Claim 文本为准）。

    namer: 可选展示名解析器（L5.display.DisplayNamer 实例，由调用方注入）
    ——附录里的环节 id / 参数键转中文；不注入时保持机器值
    （可移植性：本层不依赖任何案例与 L1 路径，展示名由上层决定）。
    """
    def seg(x: str) -> str:
        return namer.seg(x) if namer is not None else x

    r = bundle.report
    lines: list[str] = []
    lines.append(f"# {r.title}")
    lines.append("")
    # 生成时间用读者友好格式（2026-09-30 去 UTC 裸串"+00:00"；
    # 工程层时间不变——显示层只负责注明时区）
    _gt = r.generated_at
    try:
        _gt_s = _gt.strftime("%Y-%m-%d %H:%M UTC")
    except Exception:  # noqa: BLE001
        _gt_s = str(_gt)
    lines.append(f"> 源事件：{bundle.event_card.title}｜"
                 f"确定性：{bundle.event_card.certainty.zh}｜"
                 f"生成时间：{_gt_s}")
    lines.append("")
    lines.append("## 核心结论")
    lines.append(r.overall_conclusion)
    lines.append("")

    for ch in r.chapters:
        lines.append(f"## {ch.no} {ch.title}")
        lines.append("")
        for cl in ch.claims:
            lines.append(_claim_line(cl))
        # 反方观点（第六章）
        for cv in ch.counter_views:
            ev = " ".join(f"[{e}]" for e in cv.evidence_ids)
            disp = {"absorbed": "已吸收", "rejected_with_reason": "有理由驳回",
                    "open": "保留分歧（并列展示）"}[cv.disposition]
            lines.append(f"- 反方观点（{disp}）：{cv.view} {ev}")
        # 数据缺口（第八章）
        for gap in ch.data_gaps:
            lines.append(
                f"- 数据缺口 GAP：{gap.impact}"
                + (f"（替代处理：{gap.workaround}）" if gap.workaround else ""))
        if ch.no == 8 and not ch.data_gaps and not any(
                "缺口" in c.text for c in ch.claims):
            lines.append("- 本运行无数据缺口")
        lines.append("")

    # 冲击向量（第二章补充细节）
    if bundle.shock_vectors:
        lines.append("### 附：冲击向量明细")
        for sv in bundle.shock_vectors:
            # 方向语义消歧（2026-09-28）：direction 是"对目标环节的影响方向"，
            # 不是价格涨跌——写"对X环节利好/利空"避免"减产却利空"的误读
            lines.append(
                f"- {sv.id}：{sv.shock_type.zh}，幅度 "
                f"{_fmt_range(sv.magnitude_low, sv.magnitude_high, sv.magnitude_unit)}，"
                f"对{seg(sv.target_segment)}环节"
                f"{'利好' if sv.direction == 1 else '利空'}，"
                f"置信度 {sv.confidence.zh}，路径 {sv.transform_path.zh}")
            if sv.transform_chain:
                lines.append(f"  - 转换链：{' → '.join(sv.transform_chain)}")
        lines.append("")

    # 测算结果（第四章补充细节）
    if bundle.quant_results:
        lines.append("### 附：测算明细")
        for qr in bundle.quant_results:
            lines.append(
                f"- {qr.id}（{qr.method.zh}）：{qr.metric} "
                f"{_fmt_range(qr.result_low, qr.result_high, qr.result_unit)}｜"
                f"对象 {seg(qr.target)}")
            lines.append(f"  - 公式：{qr.formula}")
            for pu in qr.params_used:
                pname = namer.param(pu.param_key) if namer is not None \
                    else pu.param_key
                lines.append(
                    f"  - 参数 {pname} = {pu.value}"
                    f"（{pu.status.zh}，{pu.as_of.isoformat()}）")
            for lim in qr.limitations:
                lines.append(f"  - 局限：{lim}")
        lines.append("")

    # 未通过校验（如实声明）
    if bundle.failed_checks:
        lines.append("### 未通过校验项（如实声明）")
        for f in bundle.failed_checks:
            lines.append(f"- {f}")
        lines.append("")

    # 证据清单（第八章附表）
    # 加原文摘录（2026-09-29 用户纠查）：同一文件同页的多条证据
    # （如东吴证券成本拆分表拆出的 E016/E017/E018）靠摘录区分——
    # 无摘录时如实标注，不假装有。
    lines.append("### 附：证据清单")
    for ev in bundle.evidences:
        lines.append(
            f"- {ev.id}（{ev.source_type.value}级）{ev.source_title}"
            f"｜{ev.locator}｜口径：{ev.caliber}｜数据截至 {ev.as_of.isoformat()}")
        if ev.quote:
            lines.append(f"  - 摘录：{ev.quote[:120]}")
    lines.append("")
    lines.append(f"> 复现入口：`{bundle.trace_file}`")
    lines.append("")
    return "\n".join(lines)


def _bundle_to_dict(bundle: ReportBundle) -> dict:
    """ReportBundle → 可序列化 dict（pydantic model_dump，枚举转值）。"""
    return bundle.model_dump(mode="json")


def write_outputs(bundle: ReportBundle, out_dir: str,
                  namer: Any | None = None) -> dict:
    """落盘三件套：report.md / bundle.json /（trace 由 Pipeline 已写）。

    namer: 可选展示名解析器（附录中文名；不注入 = 保持机器值）。
    返回 {"markdown": 路径, "bundle": 路径, "out_dir": 目录}。
    """
    os.makedirs(out_dir, exist_ok=True)
    md_path = os.path.join(out_dir, "report.md")
    json_path = os.path.join(out_dir, "bundle.json")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(render_markdown(bundle, namer=namer))
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(_bundle_to_dict(bundle), f, ensure_ascii=False, indent=2)
    return {"markdown": md_path, "bundle": json_path, "out_dir": out_dir}


def console_summary(ctx: Any, trace_rows: list[dict]) -> str:
    """控制台摘要：八步状态 + 关键统计（人盯着的部分，全文在文件里）。"""
    lines = []
    for row in trace_rows:
        mark = "PASS" if row.get("ok") else "FAIL"
        if row.get("warnings"):
            first_warn = row["warnings"][0]
            lines.append(f"[{row['step']}] {mark}  ⚠ {first_warn}")
        elif row.get("error"):
            lines.append(f"[{row['step']}] {mark}  ✗ {row['error']}")
        else:
            lines.append(f"[{row['step']}] {mark}")
    b = getattr(ctx, "report_bundle", None)
    if b is not None:
        lines.append("")
        lines.append(f"报告已生成 → {b.trace_file}")
        # 拒绝数按类型分列（2026-09-26）：值域越界 ≠ 参数无值——
        # 混报会让使用者去查根本不存在的"缺数据"
        kinds: dict[str, int] = {}
        for r in ctx.quant_refusals:
            k = r.get("kind", "其他") if isinstance(r, dict) else "其他"
            kinds[k] = kinds.get(k, 0) + 1
        refusal_txt = (
            "；".join(f"{k} {v} 条" for k, v in sorted(kinds.items()))
            if kinds else "0 条")
        lines.append(
            f"测算 {len(ctx.quant_results)} 项｜拒绝计算 {refusal_txt}"
            f"｜缺口 {len(ctx.data_gaps)} 项｜"
            f"未通过校验 {len(ctx.failed_checks)} 项")
    return "\n".join(lines)

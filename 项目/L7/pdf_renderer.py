"""L7/pdf_renderer.py — ReportBundle → PDF 正式报告

复用项目已验证的中文 PDF 路线（reportlab + Windows 系统字体：
simhei.ttf 标题 / simsun.ttc 正文；宋体缺失时自动降级黑体）。

与 renderer.py 的分工：
    renderer.py      → report.md + bundle.json（机器/人两用的轻量产物）
    pdf_renderer.py  → report.pdf（交付/答辩/A4 打印的正式排版）

渲染纪律（与 renderer.py 同一套）：
1. **零业务判断**：只做结构→排版的翻译，措辞全部来自 L0 字段与
   Claim.text（不生成新句子、不改写数字）；
2. 三标前缀 [事实]/[推论]/[观点] 与证据锚点 [E001] 由 Claim 字段生成；
3. 数据缺口与未通过校验**如实渲染**——PDF 不许粉饰；
4. 中文字体自动降级（simsun→simhei→内置）；跨机器可移植性由
   降级链保证，找不到任何中文字体时如实报错而非输出乱码。

输出物：
    render_pdf(bundle, out_path) -> str   写 PDF 并返回路径
"""

from __future__ import annotations

import os
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    HRFlowable,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from L0.enums import ClaimType
from L0.report import ReportBundle

#: 附录数字格式化（复用 L5/display.py 的同一套——正文与附录口径一致，
#: 杜绝 0.22844999999999985 这类浮点噪声；2026-09-29 用户纠查）
#: 同时复用参数状态短名（"先验值待校准"——单层括号无套娃；2026-09-30）
try:  # 展示层可缺失（模块4 独立渲染场景），缺失时退化为原样输出
    from L5.display import fmt_num as _fmt_num_ext, \
        fmt_range as _fmt_range_ext, fmt_status_short as _fmt_status_ext
except Exception:  # noqa: BLE001
    _fmt_num_ext = None
    _fmt_range_ext = None
    _fmt_status_ext = None


def _fmt_status(status) -> str:
    """参数状态 → 报告短名（与正文同套文案；无 display 时用 zh 值）。"""
    if _fmt_status_ext is not None:
        return _fmt_status_ext(status)
    return getattr(status, "zh", str(status))

__all__ = ["render_pdf"]

TRI_LABEL = {
    ClaimType.FACT: "事实",
    ClaimType.INFERENCE: "推论",
    ClaimType.OPINION: "观点",
}
TRI_COLOR = {
    ClaimType.FACT: colors.HexColor("#0F6E56"),
    ClaimType.INFERENCE: colors.HexColor("#185FA5"),
    ClaimType.OPINION: colors.HexColor("#854F0B"),
}

# ---------------------------------------------------------------- 字体
_FONT_BODY = "PDFSong"
_FONT_TITLE = "PDFHei"
_registered = False


def _register_fonts() -> None:
    """注册中文字体（幂等；降级链 simsun → simhei → 报错）。

    注意：TTFont 构造与 registerFont 都不读文件（惰性），所以**必须显式
    os.path.isfile 检查**——否则宋体缺失时不会抛错、降级链形同虚设，
    直到真正渲染时才在深处炸（2026-09-26 实测踩坑）。
    """
    global _registered, _FONT_BODY
    if _registered:
        return
    font_dir = os.environ.get("WINDIR", r"C:\Windows") + r"\Fonts"
    hei = os.path.join(font_dir, "simhei.ttf")
    song = os.path.join(font_dir, "simsun.ttc")
    if not os.path.isfile(hei):
        raise RuntimeError(
            f"未找到中文字体 simhei.ttf（{hei}）——PDF 渲染需要 Windows "
            "中文字体；其他平台请将字体路径加入 WINDIR 或改用 report.md")
    pdfmetrics.registerFont(TTFont(_FONT_TITLE, hei))
    if os.path.isfile(song):
        try:
            pdfmetrics.registerFont(TTFont(_FONT_BODY, song, subfontIndex=0))
        except Exception:  # noqa: BLE001 —— 宋体文件在但解析失败，降级黑体
            _FONT_BODY = _FONT_TITLE
    else:
        _FONT_BODY = _FONT_TITLE   # 宋体缺失：显式降级（不中断）
    pdfmetrics.registerFontFamily(
        _FONT_BODY, normal=_FONT_BODY, bold=_FONT_TITLE,
        italic=_FONT_BODY, boldItalic=_FONT_TITLE)
    pdfmetrics.registerFontFamily(
        _FONT_TITLE, normal=_FONT_TITLE, bold=_FONT_TITLE,
        italic=_FONT_TITLE, boldItalic=_FONT_TITLE)
    _registered = True


# ---------------------------------------------------------------- 样式
C_DARK = colors.HexColor("#1a1a1a")
C_ACCENT = colors.HexColor("#0C447C")
C_GREY = colors.HexColor("#5f5e5a")
C_LINE = colors.HexColor("#cfcdc4")
C_BG = colors.HexColor("#F5F4EF")
C_WARN = colors.HexColor("#993C1D")


def _styles() -> dict[str, ParagraphStyle]:
    _register_fonts()
    base = dict(fontName=_FONT_BODY, fontSize=9.5, leading=15, textColor=C_DARK)

    def S(name: str, **kw: Any) -> ParagraphStyle:
        d = dict(base)
        d.update(kw)
        return ParagraphStyle(name, **d)

    return {
        "title": S("t", fontName=_FONT_TITLE, fontSize=17, leading=24,
                   textColor=C_ACCENT, spaceAfter=2),
        "meta": S("m", fontSize=8.5, leading=13, textColor=C_GREY, spaceAfter=8),
        "h2": S("h2", fontName=_FONT_TITLE, fontSize=12, leading=18,
                textColor=C_ACCENT, spaceBefore=12, spaceAfter=5),
        "concl": S("c", fontSize=10.5, leading=17, backColor=C_BG,
                   borderPadding=6),
        "body": base and S("b"),
        "claim": S("cl", fontSize=9.5, leading=15, leftIndent=10,
                   firstLineIndent=-10, spaceAfter=3),
        "counter": S("cv", fontSize=9, leading=14, leftIndent=16,
                     textColor=C_WARN, spaceAfter=3),
        "gap": S("gp", fontSize=9, leading=14, leftIndent=16,
                 textColor=C_WARN, spaceAfter=3),
        "small": S("sm", fontSize=8, leading=12, textColor=C_GREY),
    }


def _esc(t: str) -> str:
    """Paragraph 的最小转义（& < > 三个字符）。"""
    return (t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def _claim_para(cl: Any, st: dict) -> Paragraph:
    label = TRI_LABEL.get(cl.claim_type, cl.claim_type.value)
    color = TRI_COLOR.get(cl.claim_type, C_GREY)
    ev = " ".join(f"[{_esc(e)}]" for e in cl.evidence_ids)
    # 置信度对齐 MD（2026-09-30 用户反馈"MD 每条带置信度，PDF 全丢了"）：
    # 有 confidence 的条目补标注；fact 类（confidence=None）不加。
    conf = f"（置信度：{cl.confidence.zh}）" if cl.confidence else ""
    tail = " ".join(x for x in (ev, conf) if x)
    tail_html = (f' <font color="#888780">{tail}</font>') if tail else ""
    text = (
        f'<font color="#{color.hexval()[2:]}">■ [{label}]</font> '
        f"{_esc(cl.text)}{tail_html}"
    )
    return Paragraph(text, st["claim"])


def _fmt_range(lo: float, hi: float, unit: str) -> str:
    """区间 → 人读格式（优先走 L5.display 同一套格式化，无则本地兜底）。"""
    if _fmt_range_ext is not None:
        return _fmt_range_ext(lo, hi, unit)
    if lo == hi:
        return f"{lo}{unit}"
    return f"[{lo}, {hi}]{unit}"


def _fmt_value(v, digits: int = 3) -> str:
    """单值格式化（附录参数行用；无浮点噪声）。"""
    if _fmt_num_ext is not None:
        return _fmt_num_ext(v, digits)
    return str(v)


def _brief_path(p: str) -> str:
    """长路径 → 报告可读短名（2026-09-30 用户反馈"runs\\real03\\"机器话术）。

    取路径最后两段（目录/文件），分隔符归一为正斜杠——读者需要的是
    "到哪找"，不是机器的完整相对路径。取不到两段时原样返回。
    """
    parts = [x for x in (p or "").replace("\\", "/").split("/") if x]
    if len(parts) >= 2:
        return "/".join(parts[-2:])
    return p or "（未记录）"


def _fmt_dt(dt) -> str:
    """生成时间 → 读者友好格式（去 +00:00 的 UTC 裸串）。

    输入为 aware datetime（工程层保持 UTC 不变——可复现红线）；
    展示层注明时区，避免读者误读为本地时间。
    """
    try:
        return dt.strftime("%Y-%m-%d %H:%M UTC")
    except Exception:  # noqa: BLE001 —— 展示层降级不阻塞渲染
        return str(dt)


def render_pdf(bundle: ReportBundle, out_path: str,
               namer: Any | None = None) -> str:
    """ReportBundle → A4 PDF（八章 + 附表）。返回输出路径。

    namer: 可选展示名解析器（L5.display.DisplayNamer 实例，由调用方注入）
    ——附录里的环节 id / 参数键转中文；不注入时保持机器值
    （本层不依赖任何案例与 L1 路径，展示名由上层决定）。
    """
    def seg(x: str) -> str:
        return namer.seg(x) if namer is not None else x

    st = _styles()
    r = bundle.report
    story: list[Any] = []

    # ---- 封面块（标题 + 元信息）----
    story.append(Paragraph(_esc(r.title), st["title"]))
    story.append(Paragraph(
        f"源事件：{_esc(bundle.event_card.title)}　|　"
        f"确定性：{_esc(bundle.event_card.certainty.zh)}　|　"
        f"生成时间：{_fmt_dt(r.generated_at)}", st["meta"]))
    story.append(HRFlowable(width="100%", thickness=0.8, color=C_LINE,
                            spaceAfter=8))

    # ---- 核心结论 ----
    story.append(Paragraph("核心结论", st["h2"]))
    story.append(Paragraph(_esc(r.overall_conclusion), st["concl"]))

    # ---- 八章 ----
    for ch in r.chapters:
        story.append(Paragraph(f"{ch.no}　{_esc(ch.title)}", st["h2"]))
        for cl in ch.claims:
            story.append(_claim_para(cl, st))
        for cv in ch.counter_views:
            disp = {"absorbed": "已吸收", "rejected_with_reason": "有理由驳回",
                    "open": "保留分歧（并列展示）"}.get(cv.disposition, cv.disposition)
            ev = " ".join(f"[{_esc(e)}]" for e in cv.evidence_ids)
            story.append(Paragraph(
                f"· 反方观点（{disp}）：{_esc(cv.view)} "
                f'<font color="#888780">{ev}</font>', st["counter"]))
        for gap in ch.data_gaps:
            story.append(Paragraph(
                f"· 数据缺口：{_esc(gap.impact)}"
                + (f"（替代处理：{_esc(gap.workaround)}）" if gap.workaround else ""),
                st["gap"]))
        # 第 2 章「图谱视图」插图（2026-09-30 P2-11：此前标题有"图谱"
        # 却无图）。矢量绘制、随数据缺失自动跳过（不空画、不编数据）。
        if ch.no == 2:
            try:
                from L7 import charts as _charts
                cmap = _charts.draw_chain_map(bundle, namer=namer)
                if cmap is not None:
                    story.append(Spacer(1, 2))
                    story.append(cmap)
                sbar = _charts.draw_segment_bar(bundle, namer=namer)
                if sbar is not None:
                    story.append(Spacer(1, 4))
                    story.append(sbar)
            except Exception:  # noqa: BLE001 —— 图表属增强，失败不阻塞报告
                pass

    # ---- 附表（编号动态化：跳号事故修复 2026-09-29）----
    # 此前编号写死（一/二/三/四），空表不渲染时编号会跳号（一、二、四）——
    # 现在按实际渲染顺序递增，编号永远连续。
    tbl_no = 0
    _CIRCLED = "一二三四五六七八九十"

    def next_tbl(title: str) -> str:
        nonlocal tbl_no
        tbl_no += 1
        idx = _CIRCLED[tbl_no - 1] if tbl_no <= len(_CIRCLED) else str(tbl_no)
        return f"附表{idx}　{title}"

    # ---- 附表：冲击向量 ----
    if bundle.shock_vectors:
        story.append(Paragraph(next_tbl("冲击向量明细"), st["h2"]))
        rows = [["id", "类型", "幅度区间", "方向", "置信度", "转换路径"]]
        for sv in bundle.shock_vectors:
            # 方向语义消歧（2026-09-28）：对目标环节影响方向，非价格涨跌
            rows.append([
                sv.id, sv.shock_type.zh,
                _fmt_range(sv.magnitude_low, sv.magnitude_high, sv.magnitude_unit),
                f"对{seg(sv.target_segment)}环节"
                f"{'利好' if sv.direction == 1 else '利空'}",
                sv.confidence.zh, sv.transform_path.zh,
            ])
        story.append(_table(rows, st))
        for sv in bundle.shock_vectors:
            if sv.transform_chain:
                story.append(Paragraph(
                    f"{sv.id} 转换链：{_esc(' → '.join(sv.transform_chain))}",
                    st["small"]))

    # ---- 附表：测算 ----
    if bundle.quant_results:
        story.append(Paragraph(next_tbl("量化测算明细"), st["h2"]))
        for qr in bundle.quant_results:
            story.append(Paragraph(
                f"<b>{qr.id}</b>（{_esc(qr.method.zh)}）：{_esc(qr.metric)} "
                f"{_fmt_range(qr.result_low, qr.result_high, qr.result_unit)}"
                f"　|　对象 {_esc(seg(qr.target))}", st["claim"]))
            story.append(Paragraph(f"公式：{_esc(qr.formula)}", st["small"]))
            for pu in qr.params_used:
                pname = namer.param(pu.param_key) if namer is not None \
                    else pu.param_key
                story.append(Paragraph(
                    f"参数 {_esc(pname)} = {_fmt_value(pu.value)}"
                    f"（{_esc(_fmt_status(pu.status))}，{pu.as_of.isoformat()}）",
                    st["small"]))
            for lim in qr.limitations:
                story.append(Paragraph(f"局限：{_esc(lim)}", st["small"]))
            story.append(Spacer(1, 4))

    # ---- 附表：未通过校验 ----
    if bundle.failed_checks:
        story.append(Paragraph(next_tbl("未通过校验项（如实声明）"), st["h2"]))
        for f in bundle.failed_checks:
            story.append(Paragraph(f"· {_esc(f)}", st["gap"]))

    # ---- 附表：证据清单（加"摘录"列——E016/E017/E018 同文件同页，
    #      靠 quote 区分；列宽约束防首列被压成逐字竖排）----
    if bundle.evidences:
        story.append(Paragraph(next_tbl("证据清单"), st["h2"]))
        rows = [["E-id", "级别", "来源", "位置", "口径", "数据截至", "原文摘录"]]
        for ev in bundle.evidences:
            rows.append([
                ev.id, ev.source_type.value, ev.source_title,
                ev.locator, ev.caliber, ev.as_of.isoformat(),
                (ev.quote or "（未附摘录）")[:80],
            ])
        story.append(_table(rows, st, col_widths=[
            1.0 * cm, 0.9 * cm, 3.2 * cm, 3.0 * cm, 2.2 * cm, 1.7 * cm, 5.0 * cm]))

    story.append(Spacer(1, 8))
    story.append(HRFlowable(width="100%", thickness=0.5, color=C_LINE,
                            spaceAfter=4))
    # 落款去机器话术（2026-09-30 用户反馈"Skill 纯函数"泄露）：
    # 换成对读者有意义的表述（数字来源可核验 + 复现入口），
    # "纯函数/LLM 仅组织语言"这类内部机制留给附录说明文档
    story.append(Paragraph(
        f"复现入口：{_esc(_brief_path(bundle.trace_file))}　|　"
        "本报告由产业链影响分析智能体生成——文中数值均可溯源至所引证据"
        "或公开算法，叙述文字由语言模型组织", st["small"]))

    doc = SimpleDocTemplate(
        out_path, pagesize=A4,
        leftMargin=2.0 * cm, rightMargin=2.0 * cm,
        topMargin=1.8 * cm, bottomMargin=1.8 * cm,
        title=r.title, author="产业链影响分析智能体")
    doc.build(story)
    return out_path


def _table(rows: list[list[str]], st: dict,
           col_widths: list[float] | None = None) -> Table:
    """通用数据表（首行表头，样式统一）。

    col_widths: 可选列宽约束（cm 级绝对值）——证据表首列（E-id）必须有
    足够宽度，否则会被压成逐字竖排（"E016" 竖成 E/0/1/6，2026-09-29 事故）。
    不传时走 reportlab 自适应。
    """
    body = [[Paragraph(_esc(str(c)), st["small"]) for c in row] for row in rows]
    t = Table(body, repeatRows=1, hAlign="LEFT",
              colWidths=col_widths if col_widths else None)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), C_BG),
        ("FONTNAME", (0, 0), (-1, 0), _FONT_TITLE),
        ("GRID", (0, 0), (-1, -1), 0.4, C_LINE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]))
    return t

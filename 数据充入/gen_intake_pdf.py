# -*- coding: utf-8 -*-
"""gen_intake_pdf.py — 生成《L1 数据充入器 · 使用说明》PDF

复用项目已跑通的中文 PDF 生成路线（reportlab + Windows 系统字体）。
重跑：venv\\Scripts\\python 数据充入\\gen_intake_pdf.py
"""
import os

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
    XPreformatted,
)

_HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(_HERE, "L1数据充入器_使用说明.pdf")

# ---------------------------------------------------------------- 字体
pdfmetrics.registerFont(TTFont("Hei", r"C:\Windows\Fonts\simhei.ttf"))
try:
    pdfmetrics.registerFont(
        TTFont("Song", r"C:\Windows\Fonts\simsun.ttc", subfontIndex=0))
    BODY_FONT = "Song"
except Exception:  # noqa: BLE001
    BODY_FONT = "Hei"
TITLE_FONT = "Hei"
pdfmetrics.registerFontFamily(BODY_FONT, normal=BODY_FONT, bold="Hei",
                              italic=BODY_FONT, boldItalic="Hei")
pdfmetrics.registerFontFamily("Hei", normal="Hei", bold="Hei",
                              italic="Hei", boldItalic="Hei")

C_DARK = colors.HexColor("#1a1a1a")
C_ACCENT = colors.HexColor("#0F6E56")
C_GREY = colors.HexColor("#5f5e5a")
C_LIGHT = colors.HexColor("#EEF6F2")
C_LIGHT2 = colors.HexColor("#F5F4EF")
C_LINE = colors.HexColor("#cfcdc4")


def S(name, **kw):
    base = dict(fontName=BODY_FONT, fontSize=10.5, leading=17, textColor=C_DARK)
    base.update(kw)
    return ParagraphStyle(name, **base)


st_h1 = S("h1", fontName=TITLE_FONT, fontSize=19, leading=26,
          textColor=C_ACCENT, spaceAfter=2)
st_sub = S("sub", fontSize=9.5, leading=15, textColor=C_GREY, spaceAfter=12)
st_h2 = S("h2", fontName=TITLE_FONT, fontSize=13, leading=19,
          spaceBefore=13, spaceAfter=6)
st_body = S("body", spaceAfter=5)
st_item = S("item", leftIndent=14, spaceAfter=2.5)
st_small = S("small", fontSize=9.5, leading=15, textColor=C_GREY)
st_cell = S("cell", fontSize=9.5, leading=14)
st_cell_c = S("cellc", fontSize=9.5, leading=14, alignment=1)
st_flow = S("flow", fontSize=8, leading=11.5, alignment=1)
st_tree = S("tree", fontSize=9.5, leading=15)
st_code = S("code", fontSize=9, leading=14, leftIndent=8)


def P(text, style=st_body):
    return Paragraph(text, style)


def grid(data, col_widths, header_bg=C_ACCENT, zebra=True):
    t = Table(data, colWidths=col_widths, repeatRows=1)
    cmds = [
        ("GRID", (0, 0), (-1, -1), 0.5, C_LINE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]
    if header_bg:
        cmds.append(("BACKGROUND", (0, 0), (-1, 0), header_bg))
        cmds.append(("TEXTCOLOR", (0, 0), (-1, 0), colors.white))
    if zebra:
        for i in range(1, len(data)):
            if i % 2 == 0:
                cmds.append(("BACKGROUND", (0, i), (-1, i), C_LIGHT2))
    t.setStyle(TableStyle(cmds))
    return t


def flow_diagram():
    steps = [
        ("① ingest", "解析", "Python"),
        ("② extract", "抽取", "LLM ★"),
        ("③ validate", "校验", "Python"),
        ("④ adjudicate", "分级", "Python"),
        ("⑤ apply", "写回", "Python"),
    ]
    cells = []
    for i, (a, b, c) in enumerate(steps):
        cells.append(Paragraph(
            f"<b>{a}</b><br/>{b}<br/><font size=7.5 color='#0F6E56'>{c}</font>",
            st_flow))
        if i < len(steps) - 1:
            cells.append(Paragraph("→", st_flow))
    widths = [3.0 * cm] * 5
    col_w = []
    for i, w in enumerate(widths):
        col_w.append(w)
        if i < 4:
            col_w.append(0.62 * cm)
    t = Table([cells], colWidths=col_w)
    t.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, C_LINE),
        ("BOX", (0, 0), (0, 0), 0.5, C_LINE),
        ("BACKGROUND", (0, 0), (0, 0), C_LIGHT),
        ("BACKGROUND", (2, 0), (2, 0), C_LIGHT),
        ("BACKGROUND", (4, 0), (4, 0), C_LIGHT),
        ("BACKGROUND", (6, 0), (6, 0), C_LIGHT),
        ("BACKGROUND", (8, 0), (8, 0), C_LIGHT),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    return t


def footer(canvas, doc):
    canvas.saveState()
    canvas.setFont(BODY_FONT, 8)
    canvas.setFillColor(colors.HexColor("#888888"))
    canvas.drawCentredString(
        A4[0] / 2, 1.15 * cm,
        f"L1 数据充入器 · 使用说明 — 第 {doc.page} 页")
    canvas.restoreState()


def build():
    story = []

    # ---------------- 封面头 ----------------
    story.append(P("L1 数据充入器 · 使用说明", st_h1))
    story.append(P(
        "把报告 / PDF / 图片里的产业数据，自动提取、校验、分级，"
        "充入 L1 知识层。版本 v0.3（接线中）｜2026-09-20｜"
        "适用产业链：光伏（pv）", st_sub))

    # ---------------- 1 ----------------
    story.append(P("1. 这是个什么程序", st_h2))
    story.append(P(
        "一句话：<b>一个“离线数据充入工具”</b>。你把年报、研报、公告、"
        "截图丢给它，它把里面的产业数据（成本占比、集中度、扩产周期、"
        "价格传导……）自动提取、校验、分级，写进 L1 知识层的参数文件。"))
    story.append(P(
        "它解决什么问题：主分析链（L0-L8）的 29 条参数目前全是 null——"
        "测算引擎遇到未校准参数会直接拒绝计算，真报告出不来。"
        "这个工具负责把参数表“喂饱”。"))
    story.append(P("<b>三个原则：</b>"))
    story.append(P("· 大比例自动化：抽取、校验、分级、写回全自动；"
                   "人只处理极少数机器判不了的疑点；", st_item))
    story.append(P("· 不能拍脑袋：每个数字必须能回链到原文（摘录 + 页码 + "
                   "文件哈希），回链失败直接拒收；", st_item))
    story.append(P("· 全程留痕：每个数字从哪份文件、哪一页、哪句话来的，"
                   "随时可查。", st_item))
    story.append(Spacer(1, 4))
    story.append(P("<b>它不是什么：</b>"))
    story.append(P("· 不是分析系统本身（产业链分析是 L0-L8 主链的活）；", st_item))
    story.append(P("· 不联网抓数据（你给它什么，它读什么）；", st_item))
    story.append(P("· 不“猜”数字（数据不足就保持“未校准”，绝不填占位数）。", st_item))

    # ---------------- 2 ----------------
    story.append(P("2. 输入文件扔哪里", st_h2))
    tree = XPreformatted(
        "数据充入/\n"
        "├── inbox/            ← ★ 把 PDF / 图片扔这里（收件箱）\n"
        "├── snapshots/        ← 程序自动归档（快照 + 哈希登记）\n"
        "├── runs/             ← 程序自动产出（候选/裁决/日志）\n"
        "└── tools/l1_intake/  ← 程序代码", st_tree)
    story.append(tree)
    story.append(Spacer(1, 6))
    story.append(P("· 支持格式：PDF（文本版、扫描版都行）、PNG / JPG 图片"
                   "（截图、表格照片）；", st_item))
    story.append(P("· 命名建议：公司名_文档类型_年份.pdf —— 只是建议，不强制；",
                   st_item))
    story.append(P("· 放进去就行，不用做任何预处理；原文件不会被删除。", st_item))
    story.append(P("· 第一次使用前，先放一份即可——让流程先跑通一份，再批量放。",
                   st_item))

    # ---------------- 3 ----------------
    story.append(P("3. 中间有哪几步处理", st_h2))
    story.append(P("五步流水线，<b>模型（LLM）只占其中一步</b>：", st_small))
    story.append(Spacer(1, 4))
    story.append(flow_diagram())
    story.append(Spacer(1, 8))
    rows = [
        [P("<b>步骤</b>", st_cell), P("<b>做什么</b>", st_cell),
         P("<b>执行者</b>", st_cell_c)],
        [P("① ingest 解析", st_cell),
         P("PDF 逐页提文本（带页码）；扫描页 / 图表页渲染成图片；"
           "截图直接转存。产出“文本 + 页面图”两种形态。", st_cell),
         P("Python", st_cell_c)],
        [P("② extract 抽取", st_cell),
         P("找出“哪句话说了哪个参数”，输出候选（数值 + 原文串 + 摘录 + "
           "定位）；扫描件/图表走视觉通道，直接看图。", st_cell),
         P("LLM ★", st_cell_c)],
        [P("③ validate 校验", st_cell),
         P("五道机械门：完整性 → <b>原文回链</b>（数字必须在原文出现）→ "
           "口径命中（口径词典）→ 键合法 → 量纲范围。", st_cell),
         P("Python", st_cell_c)],
        [P("④ adjudicate 分级", st_cell),
         P("多个来源自动交叉：一致取中位、冲突拎出来；给出结论——"
           "入库 / 先验 / 异常 / 拒收。", st_cell),
         P("Python", st_cell_c)],
        [P("⑤ apply 写回", st_cell),
         P("改 YAML（定点行级修改）+ 登记证据台账（E 号）+ 写审计日志。",
           st_cell),
         P("Python", st_cell_c)],
    ]
    story.append(grid(rows, [2.6 * cm, 11.4 * cm, 2.4 * cm]))

    # ---------------- 4 ----------------
    story.append(P("4. 最终输出什么（改 YAML 还是弹 CLI？）", st_h2))
    story.append(P("两者都有，但<b>分工明确</b>——默认不打扰你："))
    rows = [
        [P("<b>情况</b>", st_cell), P("<b>去向</b>", st_cell),
         P("<b>你要做什么</b>", st_cell_c)],
        [P("校验全过 + 来源可信（年报/公告，或多源一致）", st_cell),
         P("自动写回 YAML（标 calibrated）", st_cell), P("不用管", st_cell_c)],
        [P("只有研报等弱来源", st_cell),
         P("自动写回 YAML（标 prior，暂不参与测算）", st_cell),
         P("不用管", st_cell_c)],
        [P("多源冲突 / 口径存疑 / 单位可疑", st_cell),
         P("进入异常队列", st_cell),
         P("在 review 界面逐条裁决", st_cell_c)],
        [P("回链失败（疑似幻觉数字）", st_cell),
         P("拒收并记录原因", st_cell), P("不用管", st_cell_c)],
    ]
    story.append(grid(rows, [6.2 * cm, 6.6 * cm, 3.6 * cm]))
    story.append(Spacer(1, 8))
    story.append(P("<b>会被改动的文件：</b>"))
    story.append(P("· 项目/L1/params/pv.yaml —— 只动对应条目的 value / status / "
                   "evidence_ids / as_of 四行；注释与结构一个都不碰"
                   "（定点行级修改）；", st_item))
    story.append(P("· 数据充入/runs/ 时间戳目录 —— 候选清单、裁决清单、"
                   "异常队列、审计日志；", st_item))
    story.append(P("· 数据充入/runs/evidence_ledger.csv —— 证据台账（每个数字的"
                   "文件/页码/原句/哈希，分配 E 号），YAML 里引用。", st_item))
    story.append(Spacer(1, 4))
    story.append(P(
        "CLI 的角色 = <b>操作台，不是刷屏工具</b>：跑完一次打印一行摘要"
        "（入库 X 条 · 异常 Y 条 · 拒收 Z 条）；只有异常队列会在交互界面里"
        "逐条请你裁决。写回是自动的——因为每条都过了五道门和分级规则；"
        "担心的数据留痕了，可复核、可修正。"))

    # ---------------- 5 ----------------
    story.append(P("5. 怎么运行（接线完成后）", st_h2))
    story.append(XPreformatted(
        "（先进入工具目录）\n"
        "cd /d C:\\Users\\A\\Desktop\\finance\\数据充入\n\n"
        "C:\\Users\\A\\Desktop\\finance\\venv\\Scripts\\python.exe "
        "-m tools.l1_intake.cli run        :: 处理 inbox 全部文件\n"
        "C:\\Users\\A\\Desktop\\finance\\venv\\Scripts\\python.exe "
        "-m tools.l1_intake.cli review     :: 处理异常队列（交互）\n"
        "C:\\Users\\A\\Desktop\\finance\\venv\\Scripts\\python.exe "
        "-m tools.l1_intake.cli status     :: 查看参数覆盖率", st_code))

    # ---------------- 6 ----------------
    story.append(P("6. 当前进度（截至 2026-09-20）", st_h2))
    story.append(P("<b>【已就绪】</b>（测试 38/38 通过）：", st_item))
    story.append(P("解析层（PDF 文本 / 页面渲染 / 图片 / 本地 OCR）｜五道校验门｜"
                   "自动分级裁决｜多模态三通道（文本/OCR/视觉）｜模型调用层"
                   "（含多模态看图）。", st_item))
    story.append(P("<b>【接线中】</b>：抽取提示词（extract）｜YAML 写回（apply）｜"
                   "异常队列界面（review）｜命令行入口（cli）。", st_item))
    story.append(P("<b>【现在就可以做】</b>：把文档先放进 inbox 备料；"
                   "跑通测试确认环境：", st_item))
    story.append(XPreformatted(
        "C:\\Users\\A\\Desktop\\finance\\venv\\Scripts\\python.exe "
        "C:\\Users\\A\\Desktop\\finance\\tests\\test_l1_intake.py", st_code))

    doc = SimpleDocTemplate(
        OUT, pagesize=A4,
        leftMargin=1.8 * cm, rightMargin=1.8 * cm,
        topMargin=1.7 * cm, bottomMargin=2.0 * cm,
        title="L1 数据充入器 · 使用说明", author="产业链影响分析项目组")
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    print("OK:", OUT)


if __name__ == "__main__":
    build()

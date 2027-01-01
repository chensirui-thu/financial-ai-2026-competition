# -*- coding: utf-8 -*-
"""gen_checklist_pdf.py — 生成《数据采购清单 · L1 参数与阈值》PDF

给"去查研报/年报数据的人"用：要查什么、去哪查、哪些不用查。
重跑：venv\\Scripts\\python 数据充入\\gen_checklist_pdf.py
"""
import os

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
    XPreformatted,
)

_HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(_HERE, "数据采购清单_L1参数与阈值.pdf")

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
C_WARN = colors.HexColor("#A32D2D")


def S(name, **kw):
    base = dict(fontName=BODY_FONT, fontSize=10.5, leading=17, textColor=C_DARK)
    base.update(kw)
    return ParagraphStyle(name, **base)


st_h1 = S("h1", fontName=TITLE_FONT, fontSize=18, leading=25,
          textColor=C_ACCENT, spaceAfter=2)
st_sub = S("sub", fontSize=9.5, leading=15, textColor=C_GREY, spaceAfter=10)
st_h2 = S("h2", fontName=TITLE_FONT, fontSize=13, leading=19,
          spaceBefore=12, spaceAfter=6)
st_h3 = S("h3", fontName=TITLE_FONT, fontSize=11, leading=16,
          spaceBefore=8, spaceAfter=4, textColor=C_ACCENT)
st_body = S("body", spaceAfter=5)
st_item = S("item", leftIndent=14, spaceAfter=2.5)
st_small = S("small", fontSize=9.5, leading=15, textColor=C_GREY)
st_cell = S("cell", fontSize=8.6, leading=12.6)
st_cell_b = S("cellb", fontName="Hei", fontSize=8.8, leading=12.8)
st_head = S("head", fontName="Hei", fontSize=9, leading=13,
            textColor=colors.white)
st_code = S("code", fontSize=9, leading=14, leftIndent=8)


def P(text, style=st_body):
    return Paragraph(text, style)


def grid(data, col_widths):
    t = Table(data, colWidths=col_widths, repeatRows=1)
    t.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, C_LINE),
        ("BACKGROUND", (0, 0), (-1, 0), C_ACCENT),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 4.5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4.5),
    ]))
    return t


def footer(canvas, doc):
    canvas.saveState()
    canvas.setFont(BODY_FONT, 8)
    canvas.setFillColor(colors.HexColor("#888888"))
    canvas.drawCentredString(
        A4[0] / 2, 1.15 * cm,
        f"数据采购清单 · L1 参数与阈值 — 第 {doc.page} 页")
    canvas.restoreState()


# ---------------------------------------------------------------------------
# 表格数据
# ---------------------------------------------------------------------------

# (序号, 参数, 查什么, 建议来源, 难度)
EDGE_ROWS_MAIN = [
    ("1", "工业硅→多晶硅·成本占比", "工业硅占硅料营业成本的比重（约 30-40%）",
     "硅料企业年报「营业成本构成」附注：通威股份、大全能源、协鑫科技", "易"),
    ("2", "工业硅→多晶硅·转嫁率", "工业硅涨价向硅料价格传导的比例（0-1）",
     "硅业分会周报价格序列回归；券商周期复盘报告", "中"),
    ("3", "硅料→硅片·成本占比", "硅料占硅片营业成本比重（主链大头，约 50-60%）",
     "隆基绿能、TCL中环年报成本构成附注", "易"),
    ("4", "硅料→硅片·转嫁率", "硅料涨价向硅片价格传导的比例",
     "同上价格序列；历史事件复盘", "中"),
    ("5", "硅片→电池·成本占比", "硅片占电池片营业成本比重",
     "通威股份、爱旭股份、钧达股份年报", "易"),
    ("6", "硅片→电池·转嫁率", "硅片涨价向电池价格传导的比例",
     "价格序列回归", "中"),
    ("7", "电池→组件·成本占比", "电池片占组件营业成本比重",
     "晶科能源、晶澳科技、天合光能、隆基绿能年报", "易"),
    ("8", "电池→组件·转嫁率", "电池涨价向组件价格传导的比例",
     "价格序列回归", "中"),
    ("9", "组件→电站·成本占比", "组件占电站系统投资比重（约 40-50%）",
     "EPC 招标公告；CPIA 光伏系统造价统计；项目可研报告", "中"),
    ("10", "组件→电站·转嫁率", "组件涨价对装机意愿的影响（非线性）",
     "配合第 24 条需求弹性；IRR 敏感性分析材料", "难"),
]

EDGE_ROWS_AUX = [
    ("11", "石英砂→硅片·成本占比", "石英坩埚摊销占硅片成本比重（数值小）",
     "硅片厂成本明细；石英股份、欧晶科技年报", "中"),
    ("12", "玻璃→组件·成本占比", "光伏玻璃占组件成本（双玻/单玻分别）",
     "福莱特、信义光能年报；组件成本拆分研报", "易"),
    ("13", "胶膜→组件·成本占比", "胶膜占组件成本（EVA/POE 分开）",
     "福斯特、海优新材年报", "易"),
    ("14", "背板→组件·成本占比", "背板占组件成本（单玻；趋势性下降）",
     "赛伍技术、中来股份年报", "中"),
    ("15", "铝边框→组件·成本占比", "边框占组件成本比重",
     "组件厂年报成本拆分；与铝价联动", "易"),
    ("16", "银浆→电池·成本占比", "银浆占电池非硅成本比重（大头）",
     "帝科股份、聚和材料年报；电池厂成本拆分", "易"),
    ("17", "逆变器→电站·成本占比", "逆变器占系统投资比重（约 5-8%）",
     "阳光电源年报；EPC 招标清单", "中"),
]

SEG_ROWS = [
    ("18", "多晶硅 CR5", "前五企业名义产能占比（注明产能口径）",
     "硅业分会/CPIA 年度统计；券商供需深度报告", "中"),
    ("19", "多晶硅扩产周期", "扩产决策→投产的月数（名义产能口径）",
     "大全/通威/协鑫扩产公告时间轴", "中"),
    ("20", "硅片 CR5", "硅片环节前五份额（产能或出货，声明其一）",
     "CPIA 统计；券商行业深度", "中"),
    ("21", "电池 CR5", "电池环节前五份额",
     "CPIA 统计；券商行业深度", "中"),
    ("22", "组件 CR5", "组件环节前五份额（名义产能或出货二选一）",
     "CPIA 统计；券商行业深度", "中"),
    ("23", "银耗（mg/片）", "单片电池银浆耗量，按技术路线分开（PERC/TOPCon/HJT）",
     "CPIA 技术路线图；技术白皮书；帝科股份资料", "中"),
    ("24", "需求价格弹性", "组件价格变动 1% 对装机量变动的弹性（回归得出）",
     "能源局装机数据 × PVInfoLink 组件价格序列，回归计算", "难"),
]

LOOP_ROWS = [
    ("25", "需求反噬·触发涨幅线", "组件涨价多少会引发装机推迟/取消（%）",
     "历史复盘：装机增速拐点与价格涨幅交叉定位", "难"),
    ("26", "需求反噬·时滞", "价格信号→排产调整的月数",
     "组件厂排产公告与价格时间轴对照", "中"),
    ("27", "供给反噬·扩产毛利率线", "行业毛利率高于多少引发扩产潮（%）",
     "历史扩产公告回溯当时行业毛利率", "中"),
    ("28", "供给反噬·产能释放时滞", "扩产决策→投产的月数（与第 19 条交叉验证）",
     "扩产公告时间轴统计", "中"),
    ("29", "替代环·双玻渗透率增速", "双玻渗透率每年提升几个百分点",
     "CPIA 渗透率序列；券商研报渗透率统计", "中"),
]

CONFIG_ROWS = [
    ("集中度档线 cr_high / cr_mid", "0.60 / 0.40",
     "寡占/中等集中的划分标准或依据出处"),
    ("产能利用率档线", "0.90 / 0.70", "光伏行业开工率与价格/传导关系的实证"),
    ("库存周转档线", "30 / 90 天", "光伏主链库存周转的行业统计（年报可算）"),
    ("客户集中度线", "0.60", "年报附注统计经验值的出处"),
    ("应收/营收预警线", "0.50", "财务分析通行阈值出处"),
    ("毛利率水位线", "0.10 / 0.0", "制造业盈利健康线研究"),
    ("应收增速报警倍数", "1.5", "「放宽信用换收入」研究出处"),
    ("资产负债率预警线", "0.70", "制造业通行预警线出处"),
    ("货币资金/有息债务线", "0.50", "偿债能力标准出处"),
    ("财务耐力档线", "0.6 / 0.35", "打分分线的经验依据"),
    ("折旧占成本先验", "0.15", "重资产行业折旧占比统计（主观项，找到依据可摘 disclosure）"),
    ("环触发兜底线", "0.15", "超额利润线的研究依据"),
]


def build():
    story = []

    story.append(P("数据采购清单 · L1 参数与阈值", st_h1))
    story.append(P(
        "给去查数据的人：要查什么、去哪查、哪些不用查。"
        "查到后把文件（PDF / 截图）直接扔进 数据充入/inbox/——"
        "充入器会自动提取、校验、写回（只改 params 与 config/thresholds 两个文件）。"
        "版本 v1.0 ｜ 2026-09-20", st_sub))

    story.append(P("怎么用这份清单", st_h2))
    story.append(P("· 第一部分是<b>必查</b>：params 里的 29 条参数，现在全是空值（null），"
                   "查出多少算多少；", st_item))
    story.append(P("· 第二部分是<b>选查</b>：config/thresholds 里的一部分需要找依据、"
                   "另一部分属于规则或主观项，<b>不用查</b>（见 2B）；", st_item))
    story.append(P("· 查数据时最要紧的一条：<b>带上口径</b>——同一个「成本占比 60%」，"
                   "营业成本口径和现金成本口径能差出一倍。口径说不清的数字会被充入器拦下。",
                   st_item))
    story.append(P("· 难度说明：易=年报/公开渠道直接可得；中=需跨文件加工或协会/研报；"
                   "难=需时间序列回归或特殊数据源。", st_small))

    # ---------------- 第一部分 ----------------
    story.append(P("第一部分 · 必查：params 29 条", st_h2))

    story.append(P("A 组 · 主链边（10 条 = 5 条边 × 成本占比 + 转嫁率）", st_h3))
    rows = [[P("序", st_head), P("参数", st_head), P("查什么", st_head),
             P("建议来源", st_head), P("难度", st_head)]]
    for r in EDGE_ROWS_MAIN:
        rows.append([P(r[0], st_cell), P(r[1], st_cell_b), P(r[2], st_cell),
                     P(r[3], st_cell), P(r[4], st_cell)])
    story.append(grid(rows, [0.8 * cm, 3.7 * cm, 4.7 * cm, 6.4 * cm, 1.0 * cm]))

    story.append(P("B 组 · 辅材边（7 条，均为成本占比）", st_h3))
    rows = [[P("序", st_head), P("参数", st_head), P("查什么", st_head),
             P("建议来源", st_head), P("难度", st_head)]]
    for r in EDGE_ROWS_AUX:
        rows.append([P(r[0], st_cell), P(r[1], st_cell_b), P(r[2], st_cell),
                     P(r[3], st_cell), P(r[4], st_cell)])
    story.append(grid(rows, [0.8 * cm, 3.7 * cm, 4.7 * cm, 6.4 * cm, 1.0 * cm]))

    story.append(P("C 组 · 环节指标（7 条）", st_h3))
    rows = [[P("序", st_head), P("参数", st_head), P("查什么", st_head),
             P("建议来源", st_head), P("难度", st_head)]]
    for r in SEG_ROWS:
        rows.append([P(r[0], st_cell), P(r[1], st_cell_b), P(r[2], st_cell),
                     P(r[3], st_cell), P(r[4], st_cell)])
    story.append(grid(rows, [0.8 * cm, 3.7 * cm, 4.7 * cm, 6.4 * cm, 1.0 * cm]))

    story.append(P("D 组 · 反噬环锚点（5 条）", st_h3))
    rows = [[P("序", st_head), P("参数", st_head), P("查什么", st_head),
             P("建议来源", st_head), P("难度", st_head)]]
    for r in LOOP_ROWS:
        rows.append([P(r[0], st_cell), P(r[1], st_cell_b), P(r[2], st_cell),
                     P(r[3], st_cell), P(r[4], st_cell)])
    story.append(grid(rows, [0.8 * cm, 3.7 * cm, 4.7 * cm, 6.4 * cm, 1.0 * cm]))

    story.append(P("查不到的怎么办（约 5 条「难」项）", st_h3))
    story.append(P("· 查不到就<b>保持空白</b>——充入器不硬凑数字。测算时缺哪条，"
                   "报告会如实标注该环节「未校准、未纳入定量」；", st_item))
    story.append(P("· 转嫁率类（第 2/4/6/8/10 条）暂时查不到时，可先不查——"
                   "系统会用 config 的议价力档位映射带给「先验区间」，"
                   "标记为 prior（来源偏弱的标记；值照常进测算）。", st_item))

    # ---------------- 第二部分 ----------------
    story.append(P("第二部分 · config/thresholds：哪些要查、哪些不用查", st_h2))

    story.append(P("2A · 值得找依据的（查到就升级 basis/证据）", st_h3))
    rows = [[P("条目", st_head), P("现值", st_head), P("找什么依据", st_head)]]
    for r in CONFIG_ROWS:
        rows.append([P(r[0], st_cell_b), P(r[1], st_cell), P(r[2], st_cell)])
    story.append(grid(rows, [4.6 * cm, 2.2 * cm, 9.8 * cm]))

    story.append(P("2B · 不用查的（规则设计 / 主观拍板项）", st_h3))
    story.append(P("· 缺数据降级线 3、投票成档线 50%、冲击区间宽度倍数 "
                   "1.0/1.5/2.0、单点保护 2%、环判据数 3/2、一体化忽略线 5%——"
                   "<b>规则设计</b>，无需外部数据；", st_item))
    story.append(P("· 情景权重 25/50/25、财务耐力权重 0.4/0.3/0.3——"
                   "<b>主观拍板项</b>（已挂 disclosure_required，报告会主动披露），"
                   "维持或团队商定即可；", st_item))
    story.append(P("· 增值税 13%——公开税制，已可查证，无需专门找。", st_item))

    # ---------------- 第三部分 ----------------
    story.append(P("第三部分 · 查询渠道速查", st_h2))
    story.append(P("· <b>年报原文（免费）</b>：巨潮资讯网 cninfo.com.cn —— 搜公司名"
                   "→ 定期报告；重点看「营业成本构成」附注；", st_item))
    story.append(P("· <b>招股说明书</b>：成本结构拆解最细（适用于近年上市的公司）；",
                   st_item))
    story.append(P("· <b>行业协会</b>：中国光伏行业协会（CPIA）年度报告与技术路线图"
                   "（渗透率、银耗、系统造价都在里面）；", st_item))
    story.append(P("· <b>价格数据</b>：硅业分会周报、PVInfoLink 报价（硅料/硅片/"
                   "电池/组件）；", st_item))
    story.append(P("· <b>券商深度研报</b>：搜「光伏产业链深度 / 成本拆分 / 供需格局」——"
                   "研报属于 C 级来源，单来源只进「先验」档，两个来源一致才自动校准；",
                   st_item))
    story.append(P("· <b>装机数据</b>：国家能源局月度/年度装机统计。", st_item))

    story.append(P("查询三条注意", st_h3))
    story.append(P("1. <b>记口径</b>：数字连同口径一起记（营业成本还是现金成本？"
                   "名义产能还是有效产能？）——充入器会校验口径是否命中词典；", st_item))
    story.append(P("2. <b>留原件</b>：PDF 或截图直接扔 inbox，作为证据底稿"
                   "（充入器要回链到原文）；", st_item))
    story.append(P("3. <b>多来源比一比</b>：同一参数尽量找 2 个来源——"
                   "一致→自动校准入库；冲突→拎出来请人裁。", st_item))

    doc = SimpleDocTemplate(
        OUT, pagesize=A4,
        leftMargin=1.8 * cm, rightMargin=1.8 * cm,
        topMargin=1.7 * cm, bottomMargin=2.0 * cm,
        title="数据采购清单 · L1 参数与阈值", author="产业链影响分析项目组")
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    print("OK:", OUT)


if __name__ == "__main__":
    build()

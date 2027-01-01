"""L7/charts.py — 报告图表（矢量绘制，零新依赖）

2026-09-30 新增（用户 P2-11："第 2 章叫图谱视图却全篇无图"）。

为什么用 reportlab 矢量而不是 matplotlib：
- 环境未安装 matplotlib，且 reportlab 已注册中文字体（simhei/simsun）；
- 矢量图直接嵌入 PDF，打印/缩放无损，答辩投屏更清晰；
- 零新依赖 = 打包白名单不用扩（工程纪律：可移植性优先）。

两张图（消费 ReportBundle，与模块4 的图表需求同源）：
  1. chain_map       链路高亮图：受冲击环节 → 下游路径，环节中文名 +
                     冲击方向着色（红=利好 绿=利空，A 股配色约定）
  2. segment_bar     逐段影响条形图：各环节的影响方向与强度（无量值时
                     用方向符号条，有测算值的环节标数值）

纪律：
- 零业务判断：只画 bundle 里已有的字段（环节序列、方向、强度、测算）；
- 数据不足如实降级：路径不足 2 环节 → 不画链路图；无测算 → 条形图
  只画方向（不编数字）；
- 中文字体不可用时如实报错（与 pdf_renderer 同款降级链）。

输出物：
    draw_chain_map(bundle, namer) -> Drawing | None
    draw_segment_bar(bundle, namer) -> Drawing | None
"""

from __future__ import annotations

from typing import Any

from reportlab.graphics.shapes import (
    Drawing,
    Line,
    Polygon,
    Rect,
    String,
)
from reportlab.lib import colors

__all__ = ["draw_chain_map", "draw_segment_bar",
           "C_UP", "C_DOWN", "C_FLAT"]

#: A 股配色约定（涨红跌绿——项目区域规范；影响方向沿用同一语义：
#: 利好=红、利空=绿）。展示用色也在 reportlab 内自持，不依赖外部主题。
C_UP = colors.HexColor("#C0392B")      # 利好（红）
C_DOWN = colors.HexColor("#1E8449")    # 利空（绿）
C_FLAT = colors.HexColor("#7F8C8D")    # 不确定/分化（灰）
C_LINE = colors.HexColor("#B9B7AE")
C_TEXT = colors.HexColor("#1a1a1a")
C_BOX = colors.HexColor("#F5F4EF")
C_BOX_HI = colors.HexColor("#FDEBD0")  # 震中环节高亮底

_FONT = "PDFHei"      # 由 pdf_renderer._register_fonts() 注册后可用


def _font_ok() -> bool:
    """字体是否已注册（本模块不自行注册——渲染入口负责）。"""
    try:
        from reportlab.pdfbase import pdfmetrics
        pdfmetrics.getFont(_FONT)
        return True
    except Exception:  # noqa: BLE001
        return False


def _seg_label(namer: Any, seg_id: str) -> str:
    return namer.seg(seg_id) if namer is not None else seg_id


def _sign_color(sign: Any) -> colors.Color:
    """ImpactSign → 配色（利好红/利空绿/其余灰）。"""
    v = getattr(sign, "value", str(sign))
    if v == "positive":
        return C_UP
    if v == "negative":
        return C_DOWN
    return C_FLAT


def draw_chain_map(bundle: Any, namer: Any = None,
                   width: float = 460, height: float = 118) -> Drawing | None:
    """链路高亮图：震中环节 → 下游链条，环节框 + 方向箭头 + 着色。

    数据源：bundle.conduction[0].paths[0]（首条路径）；
    不足 2 环节 → 返回 None（调用方如实跳过，不画空图）。
    """
    cm = getattr(bundle, "conduction", None) or []
    if not cm or not cm[0].paths:
        return None
    path = cm[0].paths[0].path
    if len(path) < 2:
        return None
    if not _font_ok():
        return None

    sign = cm[0].paths[0].sign
    color = _sign_color(sign)

    d = Drawing(width, height)
    n = len(path)
    pad = 14.0
    box_w = (width - 2 * pad) / n - 10
    box_h = 30.0
    y = height - 52.0
    target = getattr(bundle.shock_vectors[0], "target_segment", None) \
        if bundle.shock_vectors else None

    # 标题
    d.add(String(pad, height - 18, "产业链传导路径（震中 → 下游）",
                 fontName=_FONT, fontSize=10, fillColor=C_TEXT))

    for i, seg in enumerate(path):
        x = pad + i * (box_w + 10)
        is_target = (seg == target) or (i == 0 and target is None)
        d.add(Rect(x, y, box_w, box_h,
                   fillColor=C_BOX_HI if is_target else C_BOX,
                   strokeColor=color, strokeWidth=1.6 if is_target else 1.0,
                   rx=4, ry=4))
        label = _seg_label(namer, seg)
        # 中文名字体稍小以适配框宽（长名不裁——最多缩到 7pt）
        fs = 9 if len(label) <= 4 else (8 if len(label) <= 5 else 7)
        d.add(String(x + box_w / 2, y + box_h / 2 - 3.2, label,
                     fontName=_FONT, fontSize=fs, fillColor=C_TEXT,
                     textAnchor="middle"))
        if i < n - 1:
            ax = x + box_w + 1
            d.add(Line(ax, y + box_h / 2, ax + 8, y + box_h / 2,
                       strokeColor=color, strokeWidth=1.4))
            d.add(Polygon([ax + 8, y + box_h / 2,
                           ax + 4, y + box_h / 2 + 3,
                           ax + 4, y + box_h / 2 - 3],
                          fillColor=color, strokeColor=color))

    # 图例（红/绿语义与 A 股配色一致）
    lx = pad
    ly = 20.0
    d.add(Line(lx, ly + 4, lx + 16, ly + 4, strokeColor=C_UP, strokeWidth=3))
    d.add(String(lx + 20, ly, "利好方向", fontName=_FONT, fontSize=7.5,
                 fillColor=C_TEXT))
    d.add(Line(lx + 68, ly + 4, lx + 84, ly + 4, strokeColor=C_DOWN,
               strokeWidth=3))
    d.add(String(lx + 88, ly, "利空方向", fontName=_FONT, fontSize=7.5,
                 fillColor=C_TEXT))
    d.add(String(lx + 136, ly,
                 "深色框=受冲击环节；箭头方向随影响方向着色（A 股配色：红涨绿跌）",
                 fontName=_FONT, fontSize=7, fillColor=C_FLAT))
    return d


def draw_segment_bar(bundle: Any, namer: Any = None,
                     width: float = 460, height: float | None = None) -> Drawing | None:
    """逐段影响条形图：各环节方向（+强度示意），有测算值标数值。

    数据源：bundle.conduction[0].paths（各环节取其覆盖路径的 sign）
           + bundle.quant_results（有测算的环节标数值区间）。
    无路径 → 返回 None（不空画）。
    """
    cm = getattr(bundle, "conduction", None) or []
    if not cm or not cm[0].paths:
        return None
    if not _font_ok():
        return None

    # 环节方向归集（同一环节被多路径覆盖且方向不一致 → 灰"分化"）
    seg_signs: dict[str, set] = {}
    seg_order: list[str] = []
    for p in cm[0].paths:
        for s in p.path:
            if s not in seg_signs:
                seg_signs[s] = set()
                seg_order.append(s)
            seg_signs[s].add(p.sign.value)

    quant_by_target: dict[str, Any] = {}
    for qr in getattr(bundle, "quant_results", []) or []:
        quant_by_target.setdefault(qr.target, qr)

    n = len(seg_order)
    row_h = 24.0
    top = 30.0
    bot = 26.0
    height = height or (top + bot + row_h * n)
    d = Drawing(width, height)
    pad = 14.0
    label_w = 64.0
    mid_x = pad + label_w + 6
    span = (width - mid_x - pad - 90) / 2.0   # 中线两侧各半幅

    d.add(String(pad, height - 16, "各环节影响方向与幅度（相对震中向两侧展开）",
                 fontName=_FONT, fontSize=10, fillColor=C_TEXT))

    for i, seg in enumerate(seg_order):
        y = height - top - i * row_h
        svals = seg_signs[seg]
        sign_v = next(iter(svals)) if len(svals) == 1 else "mixed"
        color = (C_UP if sign_v == "positive"
                 else C_DOWN if sign_v == "negative" else C_FLAT)
        # 行基线
        d.add(Line(pad, y + 9, width - pad, y + 9,
                   strokeColor=C_LINE, strokeWidth=0.4))
        # 环节名（右对齐到标签区）
        d.add(String(pad, y + 3, _seg_label(namer, seg),
                     fontName=_FONT, fontSize=8.5, fillColor=C_TEXT))
        # 方向条：利好向右（红），利空向左（绿），不确定双向灰
        bar_h = 11.0
        qr = quant_by_target.get(seg)
        if qr is not None:
            # 有测算值：条长按 |值| 归一（上限取全部测算的最大绝对值）
            all_max = max((abs(q.result_low) for q in quant_by_target.values()
                           if q.result_low is not None), default=1.0) or 1.0
            mag = max(abs(qr.result_low or 0), abs(qr.result_high or 0))
            blen = max(6.0, min(1.0, mag / all_max) * span)
            if sign_v == "negative":
                d.add(Rect(mid_x - blen, y + 1.5, blen, bar_h,
                           fillColor=color, strokeColor=color))
            else:
                d.add(Rect(mid_x, y + 1.5, blen, bar_h,
                           fillColor=color, strokeColor=color))
            txt = (f"{qr.result_low:.1f}～{qr.result_high:.1f}{qr.result_unit}")
            tx = (mid_x - blen - 2) if sign_v == "negative" else (mid_x + blen + 4)
            anchor = "end" if sign_v == "negative" else "start"
            d.add(String(tx, y + 4, txt, fontName=_FONT, fontSize=7.5,
                         fillColor=C_TEXT, textAnchor=anchor))
        else:
            # 无测算：只画方向示意条（约定：定性方向，不标数值）
            blen = span * 0.34
            if sign_v == "negative":
                d.add(Rect(mid_x - blen, y + 1.5, blen, bar_h,
                           fillColor=color, strokeColor=color))
            elif sign_v == "positive":
                d.add(Rect(mid_x, y + 1.5, blen, bar_h,
                           fillColor=color, strokeColor=color))
            else:
                d.add(Rect(mid_x - blen, y + 1.5, blen * 2, bar_h,
                           fillColor=color, strokeColor=color))
            note = {"positive": "偏利好", "negative": "偏利空",
                    "mixed": "分化"}.get(sign_v, "不确定")
            if sign_v == "negative":
                d.add(String(mid_x - blen - 4, y + 4, note, fontName=_FONT,
                             fontSize=7.5, fillColor=C_FLAT, textAnchor="end"))
            else:
                d.add(String(mid_x + blen + 4, y + 4, note, fontName=_FONT,
                             fontSize=7.5, fillColor=C_FLAT, textAnchor="start"))

    # 中线 + 图例
    d.add(Line(mid_x, height - top + 6, mid_x, height - top - row_h * n + 12,
               strokeColor=C_LINE, strokeWidth=0.8))
    d.add(String(mid_x, height - top - row_h * n + 2, "震中",
                 fontName=_FONT, fontSize=7, fillColor=C_FLAT,
                 textAnchor="middle"))
    d.add(String(width - pad, 8,
                 "有测算值的环节标数值区间（pp）；无测算仅示意方向（不编数字）",
                 fontName=_FONT, fontSize=7, fillColor=C_FLAT,
                 textAnchor="end"))
    return d

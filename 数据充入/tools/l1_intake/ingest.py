# -*- coding: utf-8 -*-
"""tools/l1_intake/ingest.py — 输入层：PDF / 图片 → 带页码文本 + 页面渲染图

三种输入形态与采集通道（对应 schemas.SourceRef.kind）：

    PDF（有文本层）    → text 通道：pymupdf 逐页提取文本（页码锚点）
    PDF（扫描件/图表） → 渲染页为 PNG → ocr 通道（本地 rapidocr）
                                      或 vision 通道（多模态模型直读渲染图）
    图片文件（截图）   → 渲染副本 → 同上传通道

产出 PageContent：文本 + 渲染图路径（**图像证据锚点**——vision 候选
复核时直接对着页面图核数，这是多模态路径可信度的物质基础）。

设计纪律：
- 依赖 pymupdf / rapidocr / pillow 均延迟导入——缺依赖时给出明确安装
  提示，不影响其余模块被 import；
- 本层只做 I/O 与格式转换，不做任何提取判断——判断在 validate/adjudicate；
- 渲染 PNG 命名规范 `{stem}.p{页码:03d}.png`（页码从 1 起，与
  SourceRef.page 对齐）。
"""
from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass

__all__ = [
    "IngestionError",
    "PageContent",
    "ingest_pdf",
    "ingest_image",
    "ocr_text",
    "sha256_of",
]


class IngestionError(Exception):
    """输入层错误（缺依赖 / 文件不可读 / 渲染失败）。"""


@dataclass(frozen=True)
class PageContent:
    """一页（或一张图）的解析产物。"""

    source_file: str        # 源文件路径（快照）
    page: int | None        # 页码（PDF 从 1 起；图片为 None）
    text: str               # 文本内容（文本层或 OCR 结果；可能为空）
    render_path: str = ""   # 渲染 PNG 路径（图像锚点；空=未渲染）
    has_text: bool = False  # text 是否来自 PDF 文本层（False 且 text 非空 = OCR）


def sha256_of(path: str) -> str:
    """文件快照哈希（hex）。构造 SourceRef.sha256 时使用。"""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _ensure_dir(p: str) -> str:
    os.makedirs(p, exist_ok=True)
    return p


def _render_dir_default(src_path: str) -> str:
    return os.path.join(
        os.path.dirname(os.path.abspath(src_path)), "_intake_render"
    )


def ingest_pdf(
    pdf_path: str,
    out_dir: str | None = None,
    render: str | list[int] | None = "auto",
    dpi: int = 200,
) -> list[PageContent]:
    """逐页解析 PDF。

    render 策略：
        "auto"（默认）  只渲染无文本层的页（扫描件）；
        "all"           全部页渲染——正文页也可能含图/表（数据充入场景
                        若要用 vision 读表格页，传 "all" 或页号列表）；
        [1, 5, 12]      指定页码渲染；
        None            不渲染（只取文本时最快）。
    """
    try:
        import pymupdf as fitz
    except ImportError:
        try:
            import fitz  # 旧包名兼容
        except ImportError as e:  # pragma: no cover
            raise IngestionError(
                "需要 pymupdf：venv\\Scripts\\pip install pymupdf"
            ) from e

    if not os.path.isfile(pdf_path):
        raise IngestionError(f"文件不存在: {pdf_path}")
    out_dir = _ensure_dir(out_dir or _render_dir_default(pdf_path))
    stem = os.path.splitext(os.path.basename(pdf_path))[0]

    doc = fitz.open(pdf_path)
    try:
        pages: list[PageContent] = []
        for i, page in enumerate(doc, start=1):
            text = (page.get_text() or "").strip()
            need = (
                render == "all"
                or (render == "auto" and not text)
                or (isinstance(render, (list, tuple)) and i in render)
            )
            render_path = ""
            if need:
                render_path = os.path.join(out_dir, f"{stem}.p{i:03d}.png")
                page.get_pixmap(dpi=dpi).save(render_path)
            pages.append(PageContent(
                source_file=pdf_path, page=i, text=text,
                render_path=render_path, has_text=bool(text),
            ))
        return pages
    finally:
        doc.close()


def ingest_image(image_path: str, out_dir: str | None = None) -> PageContent:
    """图片（截图/表格照片）：转存标准化 PNG 副本，文本留空（由 OCR/vision 补齐）。"""
    try:
        from PIL import Image
    except ImportError as e:  # pragma: no cover
        raise IngestionError(
            "需要 pillow：venv\\Scripts\\pip install pillow"
        ) from e

    if not os.path.isfile(image_path):
        raise IngestionError(f"文件不存在: {image_path}")
    out_dir = _ensure_dir(out_dir or _render_dir_default(image_path))
    stem = os.path.splitext(os.path.basename(image_path))[0]
    render_path = os.path.join(out_dir, f"{stem}.img.png")

    if os.path.abspath(render_path) != os.path.abspath(image_path):
        Image.open(image_path).convert("RGB").save(render_path)
    else:
        render_path = image_path
    return PageContent(
        source_file=image_path, page=None, text="",
        render_path=render_path, has_text=False,
    )


_OCR_ENGINE = None


def _ocr_engine():
    """rapidocr 引擎单例（模型加载耗时，进程内复用）。"""
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        try:
            from rapidocr_onnxruntime import RapidOCR
        except ImportError as e:  # pragma: no cover
            raise IngestionError(
                "需要 rapidocr-onnxruntime："
                "venv\\Scripts\\pip install rapidocr-onnxruntime"
            ) from e
        _OCR_ENGINE = RapidOCR()
    return _OCR_ENGINE


def ocr_text(png_path: str) -> tuple[str, float]:
    """本地 OCR（rapidocr）→ (整页文本, 平均置信度)。

    无文本层页的 ocr 通道入口：输出文本作为该页 page_text 参与回链。
    置信度低不在此拦截——交给 validate/adjudicate 与 vision 通道交叉处理。
    """
    if not os.path.isfile(png_path):
        raise IngestionError(f"文件不存在: {png_path}")
    engine = _ocr_engine()
    result, _elapse = engine(png_path)
    if not result:
        return "", 0.0
    texts = [str(line[1]) for line in result]
    scores = [float(line[2]) for line in result]
    return "\n".join(texts), (sum(scores) / len(scores) if scores else 0.0)

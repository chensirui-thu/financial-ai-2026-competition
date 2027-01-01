"""L2/extractor.py — 文档结构化提取（L2 数据层 · 模块1 领走）

接口契约存根：PDF/公告/年报 → 结构化字段，**必须保留页码锚点**
（否则引用无法核验——架构文档 §3.2 接口约定的第一条）。

三条铁律（与 corpus_search 相同）：
1. 每条提取结果带 source + source_level；
2. 提取不到返回 None 并附 reason，禁止编造；
3. 数值保留原文的时间/口径/范围限定。

依赖纪律：只 import L0 + 标准库；禁止 skills/orchestrator/llm。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from L0.enums import EvidenceLevel

__all__ = ["ExtractedNumber", "ExtractedTable", "extract_numbers", "extract_table"]


@dataclass(frozen=True)
class ExtractedNumber:
    """单个提取数值：factcheck 数字核对的最小单位。"""

    label: str                 # 含义（如：硅料占营业成本比重）
    value: float
    unit: str
    caliber: str               # 口径（原文怎么限定就怎么记，禁止归一化省略）
    locator: str               # 页码锚点（file.pdf#page）
    quote: str                 # 原文句子（数字核对锚点，必填）
    as_of: str                 # 数据截止日（ISO 日期字符串）
    source_level: EvidenceLevel
    confidence: float          # 提取置信度 0-1（OCR/版面解析的不确定性）


@dataclass(frozen=True)
class ExtractedTable:
    """整表提取：行列结构 + 每格的数值属性。"""

    title: str
    locator: str
    header: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]
    source_level: EvidenceLevel
    caliber_notes: tuple[str, ...] = ()   # 表注里的口径限定（原文照录）


def extract_numbers(
    pdf_path: str,
    target_fields: list[str],
    page_range: tuple[int, int] | None = None,
) -> list[ExtractedNumber]:
    """从 PDF 提取指定字段的数值。

    target_fields: 想要的字段名列表（如 ["营业成本", "工业硅采购额"]）；
    返回按字段匹配的结果，未命中字段不返回（调用方按 miss 处理转 DataGap）。

    实现注意（模块1）：
    - quote 必填：没抓到原文句子的数字宁可丢弃，不许无锚点输出；
    - confidence < 阈值的低置信结果照常返回，由 L6/Skill 裁决是否采信
      （工具不做"采信"判断——那是判断，不是 I/O）。
    """
    raise NotImplementedError(
        "extract_numbers 由模块1 实现（页码锚点与原文摘录必填）；"
        "当前为接口存根"
    )


def extract_table(
    pdf_path: str,
    page: int,
) -> ExtractedTable:
    """提取单页整表（年报成本构成表等）。"""
    raise NotImplementedError("extract_table 由模块1 实现；当前为接口存根")

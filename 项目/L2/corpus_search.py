"""L2/corpus_search.py — 冻结语料库检索（L2 数据层 · 模块1 领走）

本文件是**接口契约存根**：签名与输入输出纪律已冻结，实现由模块1 完成。
实现前调用一律 NotImplementedError——宁可炸响，不可静默返回假数据。

模块1 实现时必须遵守的契约（写进交接文档的三条铁律，源自架构文档 §3.2）：
1. 每条返回带 source（来源）+ source_level（A/B/C 分级，对应 L0 EvidenceLevel）；
2. 取不到就返回空结果并附 miss_reason——**禁止编造**；
3. 数值必须保留原文的时间/口径/范围限定（caliber 字段不许丢）。

依赖纪律（同 L2 其他文件）：只 import L0 + 标准库；禁止 skills/orchestrator/llm。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from L0.enums import EvidenceLevel

__all__ = ["SearchHit", "SearchResult", "corpus_search"]


@dataclass(frozen=True)
class SearchHit:
    """单条检索命中。模块1 实现时字段可增不可减、不可改名。"""

    doc_id: str                       # 语料文件 id（index.csv 主键）
    title: str                        # 来源名
    locator: str                      # 页码锚点（如 annual_2025.pdf#37）
    snippet: str                      # 命中片段摘录（factcheck 的核对锚点）
    source_level: EvidenceLevel       # A/B/C
    as_of: str                        # 数据截止日（ISO 日期字符串）
    caliber: str                      # 口径声明（无口径概念填 not_applicable）
    score: float                      # 检索相关性分数（实现方自定义算法）


@dataclass(frozen=True)
class SearchResult:
    """检索返回：hits 非空必有内容；空结果必须带 miss_reason（铁律2）。"""

    hits: tuple[SearchHit, ...] = ()
    miss_reason: str | None = None    # 空结果时的原因（语料无此主题/级别过滤后为空…）
    corpus_version: str | None = None # 语料库版本（可复现性锚点）


def corpus_search(
    query: str,
    min_level: EvidenceLevel = EvidenceLevel.B,
    top_k: int = 10,
    corpus_root: str | None = None,
    filters: dict[str, Any] | None = None,
) -> SearchResult:
    """在冻结语料库中检索证据。

    参数
    ----
    query       检索词（自然语言或关键词）
    min_level   最低可接受证据级别（A 最严；传 B 时 A/B 都算命中）
    top_k       最多返回条数
    corpus_root 语料库根目录（默认取 L1/corpus/，约定 index.csv 为索引）
    filters     附加过滤（如 {"doc_type": "annual_report"}，实现方定义）

    实现注意（模块1）：
    - 严格离线：只读 corpus_root 下的冻结文件，禁止联网；
    - 返回按 score 降序；
    - 任何"查不到"都必须在 miss_reason 里说明白，不许返回空 hits 且
      miss_reason=None——那是"没查"不是"查了没有"。
    """
    raise NotImplementedError(
        "corpus_search 由模块1 实现（见文件头契约三铁律）；"
        "当前为接口存根，先冻结签名防三方并行开发时漂移"
    )

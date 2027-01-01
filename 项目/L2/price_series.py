"""L2/price_series.py — 价格序列读取（L2 数据层 · 模块1 领走）

接口契约存根：返回的价格序列必须带 unit、口径（caliber）、source
（架构文档 §3.2 三铁律），供 S1 冲击量化与 demand_elasticity 校准消费。

依赖纪律：只 import L0 + 标准库；禁止 skills/orchestrator/llm。
"""
from __future__ import annotations

from dataclasses import dataclass

from L0.enums import EvidenceLevel

__all__ = ["PricePoint", "PriceSeries", "get_price_series", "price_change_pct"]


@dataclass(frozen=True)
class PricePoint:
    """单个价格观测点。"""

    date: str          # ISO 日期（ yyyy-mm-dd ）
    value: float
    caliber_note: str | None = None   # 该点特殊口径备注（如：停牌期间为评估价）


@dataclass(frozen=True)
class PriceSeries:
    """一段价格序列。转嫁率/弹性校准的输入（口径混用是第一大错误来源，
    三处口径字段一个都不许省）。"""

    series_id: str             # 序列标识（如 polysilicon_spot_weekly）
    name: str                  # 序列名（多晶硅致密料现货周均价）
    unit: str                  # 元/kg 等
    caliber: str               # 口径（含税/不含税；周均价算法；规格品种）
    source: str                # 来源（硅业分会周报等）
    source_level: EvidenceLevel
    as_of: str                 # 数据截止日（ISO 日期）
    points: tuple[PricePoint, ...]


def get_price_series(
    series_id: str,
    start: str | None = None,
    end: str | None = None,
    corpus_root: str | None = None,
) -> PriceSeries | None:
    """读取价格序列（None = 没有此序列，调用方转 DataGap，禁止编造）。

    start/end: ISO 日期字符串，含端点。
    """
    raise NotImplementedError(
        "get_price_series 由模块1 实现；当前为接口存根"
    )


def price_change_pct(
    series: PriceSeries,
    base_window: tuple[str, str],
    compare_window: tuple[str, str],
) -> float:
    """两窗口均价变动百分比：(compare_mean - base_mean) / base_mean × 100。

    实现注意（模块1）：
    - 窗口内无数据点 → 抛错并说明，禁止静默返回 0；
    - 基期口径（涨幅相对什么基准）必须在返回前的调用方处声明——
      本函数只算数，L1/ontology 的 price_basis 词条管口径纪律。
    """
    raise NotImplementedError(
        "price_change_pct 由模块1 实现（窗口校验 + 均价算法声明）；"
        "当前为接口存根"
    )

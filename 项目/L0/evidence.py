"""L0/evidence.py — L0 证据契约（v1.1，2026-09-15 修复版）

实现《L0契约设计.md》§2。三个结构：

- Evidence         证据条目：S3 产出 → 全链引用（id 前缀 E）
- EvidenceRequest  证据需求单：S2 产出 → S3 消费（待采集清单的闭环载体，前缀 ER）
- DataGap          数据缺口：S3 出口产出 → S7 第八章必填内容（前缀 GAP）

结构性约束（本层允许）：id 前缀格式（v1.1：正则收紧为 ASCII [0-9]，
且 pattern 声明进 Field 使导出 JSON Schema 带约束）、未知字段拒绝、枚举类型。
业务判断（不进本层）：
- "A 级证据 quote 必填" → L6 断言 / 模块1 extractor 保证（设计稿 §10-1 待拍板）；
- "EvidenceRequest.filled_by 为空 → 转 DataGap" → S3 状态逻辑；
- "filled_by 引用的证据是否真实存在" → L6 交叉校验（本层只查 id 格式）。
"""

from __future__ import annotations

import re
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from L0.enums import EvidenceLevel

__all__ = ["Evidence", "EvidenceRequest", "DataGap"]


class Evidence(BaseModel):
    """证据条目：一条可核验的证据。S3 产出，全链以 E-id 引用。

    页码锚点 locator 是"引用可核验"的最小单位，缺失即空话；
    数值口径 caliber 必填（无口径概念填 not_applicable）——
    口径混用是量化错误第一大来源，必须在结构层强制。
    """

    model_config = ConfigDict(extra="forbid")

    id: str = Field(..., pattern=r"E[0-9]+", description="证据号，E 前缀递增（如 E001）")
    source_type: EvidenceLevel = Field(
        ..., description="证据分级：A 一手 / B 二手 / C 三手（判定标准在 corpus/index.csv 规范）"
    )
    source_title: str = Field(..., description="来源名（公告标题/报告名/文件名）")
    locator: str = Field(..., description="页码锚点：文件名#页码（如 annual_2025.pdf#37）")
    as_of: date = Field(..., description="数据时效：数据截止日，非采集日")
    caliber: str = Field(..., description="口径声明（如 营业成本口径/名义产能）；无口径概念填 not_applicable")
    quote: str | None = Field(
        None, description="原文摘录，factcheck 数字核对锚点；A 级必填规则在 L6（§10-1 待拍板）"
    )
    url_or_path: str | None = Field(None, description="在线路径或冻结语料库内路径")
    retrieved_at: datetime = Field(..., description="采集时间（trace 留痕用；显式传入，不取隐式当前时间）")

    @field_validator("id")
    @classmethod
    def _check_id(cls, v: str) -> str:
        if not re.fullmatch(r"E[0-9]+", v):
            raise ValueError(f"Evidence.id 必须形如 'E001'（E+数字），收到: {v!r}")
        return v


class EvidenceRequest(BaseModel):
    """证据需求单：S2 检查参数校准状态后发出的待采集清单条目，S3 消费。

    filled_by 为空 → S3 出口自动转 DataGap（该转换是状态逻辑，不在本层）。
    """

    model_config = ConfigDict(extra="forbid")

    id: str = Field(..., pattern=r"ER[0-9]+", description="需求单号，ER 前缀递增（如 ER001）")
    what: str = Field(..., description="要什么数据/什么口径（如：硅料→硅片成本占比，营业成本口径）")
    why: str = Field(..., description="挂哪个参数/哪步要用（如：edge cost_share 校准，S5 敏感性）")
    min_level: EvidenceLevel = Field(..., description="最低可接受证据级别（关键系数 A，辅助可 B）")
    filled_by: list[str] = Field(
        default_factory=list, description="满足本需求的 Evidence id 列表；空列表表示尚未采到"
    )

    @field_validator("id")
    @classmethod
    def _check_id(cls, v: str) -> str:
        if not re.fullmatch(r"ER[0-9]+", v):
            raise ValueError(f"EvidenceRequest.id 必须形如 'ER001'（ER+数字），收到: {v!r}")
        return v

    @field_validator("filled_by")
    @classmethod
    def _check_filled_by(cls, v: list[str]) -> list[str]:
        for eid in v:
            if not re.fullmatch(r"E[0-9]+", eid):
                raise ValueError(f"filled_by 的元素必须为 E 前缀证据 id，收到: {eid!r}")
        return v


class DataGap(BaseModel):
    """数据缺口：S3 出口对未满足的 EvidenceRequest 的如实声明。

    第八章"证据清单与数据缺口"的必填内容来源——不是渲染时人肉补的。
    """

    model_config = ConfigDict(extra="forbid")

    id: str = Field(..., pattern=r"GAP[0-9]+", description="缺口号，GAP 前缀递增（如 GAP001）")
    request_id: str = Field(..., pattern=r"ER[0-9]+", description="源自哪个 EvidenceRequest（ER 前缀 id）")
    impact: str = Field(..., description="对结论的影响（如：该系数未校准，S5 拒绝计算该路径）")
    workaround: str | None = Field(
        None, description="替代处理（降级定性/区间表述/列入边界声明）；无则 None"
    )

    @field_validator("id")
    @classmethod
    def _check_id(cls, v: str) -> str:
        if not re.fullmatch(r"GAP[0-9]+", v):
            raise ValueError(f"DataGap.id 必须形如 'GAP001'（GAP+数字），收到: {v!r}")
        return v

"""L0/shock.py — L0 冲击向量契约（v1.1，2026-09-15 修复版）

实现《L0契约设计.md》§5。两个结构：

- ShockVector        冲击向量：S1 产出（调 skills/shock_transform），S4/S5 消费（SH 前缀）
- UnquantifiablePart 无法量化的部分：如实声明，禁止硬凑数字的纪律载体

结构性约束（本层允许）：id 前缀格式、event_id/证据 E 前缀、
target_segment 非空、direction ∈ {+1, -1}、magnitude_low ≤ magnitude_high、
transform_chain 非空、float 字段拒绝 NaN/Inf（allow_inf_nan=False）。

符号约定（v1.1 拍板，幅度带符号——约定乙）：
- magnitude_* 携带符号：正值 = 价格/成本上升，负值 = 下降；
- direction 表达的是"对 target_segment 环节的利空/利好"（+1 利好 / -1 利空），
  不表达"涨跌"——例如上游成本冲击对上游环节 direction=-1、幅度为正（成本上升），
  对下游环节 direction 可能相反，幅度符号由各路径自身的价格/成本变化决定；
- 因此 direction 与 magnitude 符号**允许同号或异号**，不存在"利好必配负幅度"的矛盾，
  L6 校验检查"direction 与传导末端 sign 的方向一致性"，不检查幅度符号。

业务判断（不进本层）：
- "certainty → 区间宽度与 confidence 的映射规则" → skills/shock_transform + L1 thresholds.yaml
  （enforced 窄区间+confidence≥mid；effective 中区间+mid；announced 宽区间+low）；
- "幅度取值是否有依据、链是否推得对"      → L6 断言（evidence_ids 空则打回）；
- "unquantifiable 是否真的无法量化"        → S1/S6 抽查，L0 只保证字段在。
"""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from L0.enums import Confidence, ShockPath, ShockType

__all__ = ["ShockVector", "UnquantifiablePart"]


class UnquantifiablePart(BaseModel):
    """无法量化的部分：三字段说清"是什么、为什么、怎么处理"。

    "无法量化就如实写 unquantifiable，禁止硬凑数字"这条得分纪律的
    结构载体——S7 第八章与边界声明直接消费。
    """

    model_config = ConfigDict(extra="forbid")

    aspect: str = Field(..., description="哪个方面无法量化（如：技术路线替代速度）")
    reason: str = Field(..., description="为什么（无数据 / 无先例 / 影响机制不清）")
    treatment: str = Field(..., description="处理方式（降级定性 / 仅方向性提示 / 列入边界声明）")


class ShockVector(BaseModel):
    """冲击向量：从定性跨到定量的唯一桥梁（缺陷②的解法）。

    幅度一律区间表述：单点估计时 low=high，禁止占位值——
    要么有证据，要么进 unquantifiable。
    """

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    id: str = Field(..., pattern=r"SH[0-9]+", description="冲击号，SH 前缀递增（如 SH001）")
    event_id: str = Field(..., pattern=r"EV[0-9]+", description="源事件 EV 前缀 id")
    shock_type: ShockType = Field(..., description="price 价格 / quantity 数量 / cost 成本")
    target_segment: str = Field(
        ..., min_length=1, description="首先受冲击的环节 id（如 seg_polysilicon，对应 chains 拓扑）"
    )
    direction: int = Field(..., description="+1 利好 / -1 利空（对目标环节）")
    magnitude_low: float = Field(..., description="幅度区间下限")
    magnitude_high: float = Field(..., description="幅度区间上限（单点估计时 low=high，禁止占位值）")
    magnitude_unit: str = Field(..., description="单位（% / 元/kg / 万吨 …）")
    caliber: str = Field(..., description="口径声明（无口径概念填 not_applicable）")
    confidence: Confidence = Field(..., description="与 event.certainty 挂钩的规则映射结果")
    transform_chain: list[str] = Field(
        ...,
        min_length=1,
        description="转换链留痕：政策类为 约束→行为→数量/成本 各环节描述，逐环可查",
    )
    transform_path: ShockPath = Field(..., description="direct 直接路径 / constraint_chain 约束链路径")
    evidence_ids: list[str] = Field(
        ...,
        description="幅度取值依据，E 前缀证据 id 列表；空列表是否合法由 L6 断言（S1 出口必查）",
    )
    unquantifiable: list[UnquantifiablePart] = Field(
        default_factory=list, description="无法量化的部分，如实声明"
    )

    @field_validator("evidence_ids")
    @classmethod
    def _check_evidence_ids(cls, v: list[str]) -> list[str]:
        for eid in v:
            if not re.fullmatch(r"E[0-9]+", eid):
                raise ValueError(f"evidence_ids 的元素必须为 E 前缀证据 id，收到: {eid!r}")
        return v

    @field_validator("id")
    @classmethod
    def _check_id(cls, v: str) -> str:
        if not re.fullmatch(r"SH[0-9]+", v):
            raise ValueError(f"ShockVector.id 必须形如 'SH001'（SH+数字），收到: {v!r}")
        return v

    @field_validator("event_id")
    @classmethod
    def _check_event_id(cls, v: str) -> str:
        if not re.fullmatch(r"EV[0-9]+", v):
            raise ValueError(f"ShockVector.event_id 必须为 EV 前缀事件 id，收到: {v!r}")
        return v

    @field_validator("direction")
    @classmethod
    def _check_direction(cls, v: int) -> int:
        if v not in (1, -1):
            raise ValueError(f"direction 必须为 +1 或 -1，收到: {v!r}")
        return v

    @model_validator(mode="after")
    def _check_interval(self) -> "ShockVector":
        """结构性校验：区间下限不高于上限（纯区间逻辑，允许在本层）。"""
        if self.magnitude_low > self.magnitude_high:
            raise ValueError(
                f"magnitude_low({self.magnitude_low}) 大于 magnitude_high({self.magnitude_high})："
                "区间倒置"
            )
        return self

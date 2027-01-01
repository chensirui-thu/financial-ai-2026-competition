"""L0/quant.py — L0 测算结果契约（v1.1，2026-09-15 修复版）

实现《L0契约设计.md》§7。三个结构：

- QuantResult  测算结果：S5 产出（Skill 纯函数计算），S6/S7 消费（Q 前缀）
- ParamUsage   参数快照：S5 使用参数时的状态定格，审计与复现的依据
- Baseline     反事实基准：无此冲击的对照场景，"影响多大"的参照系

结构性约束（本层允许）：id 前缀格式、证据 E 前缀、
result_low ≤ result_high、params_used 非空（每个测算必须留参数快照）、
ParamUsage 快照完整性、float 字段拒绝 NaN/Inf（v1.1，allow_inf_nan=False——
NaN 绕过 low>high 比较的漏洞已封堵）。

业务判断（不进本层）：
- "用了 uncalibrated 参数" → tools/chain_query 查询入口拒绝 + L6 参数校准完备校验
  （本层只保证 status 字段在，快照会如实记录违规使用——但入口就该拦住）；
- "公式与参数是否匹配、方法选得对不对"  → L6 断言；
- "baseline 构造是否合理"               → L6 数据自洽性校验。
"""

from __future__ import annotations

import re
from datetime import date

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from L0.enums import Horizon, ParamStatus, QuantMethod

__all__ = ["QuantResult", "ParamUsage", "Baseline"]


class ParamUsage(BaseModel):
    """参数快照：S5 取用参数那一刻的定格。

    为什么是快照而不是引用：S6"参数校准完备"校验要检查"S5 用的时候是什么状态"。
    引用 live 对象会因事后校准而失真；快照让 trace 与复现成立——
    params 事后变了不影响既有测算的追溯。
    """

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    param_key: str = Field(
        ...,
        description="参数名（如 edge:seg_polysilicon->seg_wafer.cost_share，对应 L1/params 键）",
    )
    value: float = Field(..., description="本次取值")
    status: ParamStatus = Field(
        ...,
        description="使用时的校准状态快照（calibrated / prior_uncalibrated / uncalibrated）",
    )
    evidence_ids: list[str] = Field(..., description="该值的证据，E 前缀 id 列表")
    as_of: date = Field(..., description="参数时点（数据截止日）")

    @field_validator("evidence_ids")
    @classmethod
    def _check_evidence_ids(cls, v: list[str]) -> list[str]:
        for eid in v:
            if not re.fullmatch(r"E[0-9]+", eid):
                raise ValueError(f"ParamUsage.evidence_ids 的元素必须为 E 前缀证据 id，收到: {eid!r}")
        return v


class Baseline(BaseModel):
    """反事实基准：无此冲击、其他条件不变的对照场景。

    没有 baseline，"影响多大"无从谈起；历史类比（method=analogy）本质上
    就是构造对照组——construction 字段描述可比事件。
    """

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    description: str = Field(..., description="基准场景描述（如：无此冲击，2026H2 硅料价格维持 Q1 均值）")
    construction: str = Field(..., description="构造方法（历史均值 / 趋势外推 / 类比对照）")
    value: float | None = Field(None, description="基准值（有的话；纯定性对照可为 None）")
    value_unit: str | None = Field(None, description="基准值单位")
    evidence_ids: list[str] = Field(..., description="构造依据，E 前缀证据 id 列表")

    @field_validator("evidence_ids")
    @classmethod
    def _check_evidence_ids(cls, v: list[str]) -> list[str]:
        for eid in v:
            if not re.fullmatch(r"E[0-9]+", eid):
                raise ValueError(f"Baseline.evidence_ids 的元素必须为 E 前缀证据 id，收到: {eid!r}")
        return v

    @model_validator(mode="after")
    def _check_value_unit_pair(self) -> "Baseline":
        """结构性校验：value 与 value_unit 成对出现（要么都有，要么都无）。"""
        if (self.value is None) != (self.value_unit is None):
            raise ValueError(
                f"value({self.value}) 与 value_unit({self.value_unit}) 必须成对出现："
                "要么都填（定量基准），要么都空（定性对照）"
            )
        return self


class QuantResult(BaseModel):
    """测算结果：所有数字来自 Skill 纯函数，LLM 输出数字一律不采信。

    params_used 是关键审计结构——"这个数字用了哪些参数、参数当时什么状态"
    由它变得可审计；S7 第四章"方法局限"直接消费 limitations。
    """

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    id: str = Field(..., pattern=r"Q[0-9]+", description="测算号，Q 前缀递增（如 Q001）")
    target: str = Field(..., description="测算对象（环节 id 或 firm_id）")
    metric: str = Field(..., description="指标（毛利率变动幅度 / 净利影响 / 产能利用率 …）")
    method: QuantMethod = Field(
        ...,
        description="sensitivity 敏感性 / scenario 情景 / elasticity 弹性 / analogy 类比 / financial_check 财务验证",
    )
    formula: str = Field(
        ...,
        description="公式文本（如 Δ毛利率 = -cost_share × Δ价格 × (1-pass_through)）",
    )
    params_used: list[ParamUsage] = Field(
        ...,
        min_length=1,
        description="参数快照列表，至少一条（无参数的测算也要快照常量假设）",
    )
    result_low: float = Field(..., description="结果区间下限")
    result_high: float = Field(..., description="结果区间上限（单点结果 low=high）")
    result_unit: str = Field(..., description="结果单位（pp / % / 亿元 …）")
    baseline: Baseline = Field(..., description="反事实基准（必填）")
    horizon: Horizon | None = Field(None, description="适用时间层（不分层的测算可为 None）")
    limitations: list[str] = Field(
        ...,
        min_length=1,
        description="方法局限，至少一条（第四章'方法局限'必填内容——没有局限的方法不存在）",
    )
    evidence_ids: list[str] = Field(..., description="依据，E 前缀证据 id 列表")

    @field_validator("id")
    @classmethod
    def _check_id(cls, v: str) -> str:
        if not re.fullmatch(r"Q[0-9]+", v):
            raise ValueError(f"QuantResult.id 必须形如 'Q001'（Q+数字），收到: {v!r}")
        return v

    @field_validator("evidence_ids")
    @classmethod
    def _check_evidence_ids(cls, v: list[str]) -> list[str]:
        for eid in v:
            if not re.fullmatch(r"E[0-9]+", eid):
                raise ValueError(f"evidence_ids 的元素必须为 E 前缀证据 id，收到: {eid!r}")
        return v

    @model_validator(mode="after")
    def _check_interval(self) -> "QuantResult":
        """结构性校验：结果区间不倒置。"""
        if self.result_low > self.result_high:
            raise ValueError(
                f"result_low({self.result_low}) 大于 result_high({self.result_high})：区间倒置"
            )
        return self

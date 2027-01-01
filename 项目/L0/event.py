"""L0/event.py — L0 事件卡契约（v1.1，2026-09-15 修复版）

实现《L0契约设计.md》§4。两个结构：

- EventCard   事件卡：S0 产出（自然语言→结构化事件卡），全链输入源头（EV 前缀）
- EventNumber 事件携带的关键数值（嵌套在 EventCard.key_numbers，无独立前缀）

结构性约束（本层允许）：id 前缀格式、announced_at ≤ occurred_at、
key_numbers 的 evidence_id 必填（禁止无出处数字）、certainty/reversibility 枚举、
source_ids 至少一条（v1.1：事件是全链源头，禁止零证据事件——
与 EventNumber"数字禁止无出处"纪律对称）、
float 字段拒绝 NaN/Inf（v1.1，allow_inf_nan=False）。

业务判断（不进本层）：
- "fact 类 parse_claims 必须挂证据"            → L6 断言（Claim 结构已保证字段在）；
- "certainty 判档是否正确"（公告≠强制）        → S0 状态 + Skill 判据 + L6 抽查；
- "event_type 词表是否用对"                    → S0 提示词约束（词表 §10-3 待拍板），
  本层刻意保持开放词表 str，不做机器约束。
"""

from __future__ import annotations

import re
from datetime import date

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from L0.claim import Claim
from L0.enums import Certainty, Reversibility

__all__ = ["EventCard", "EventNumber"]


class EventNumber(BaseModel):
    """事件携带的关键数值：S1 冲击量化三条转换路径的起步原料。

    数字禁止无出处：evidence_id 必填——数字的合法性由结构保证，
    不由模型自觉保证（"LLM 输出的数字一律不采信"的教训落点）。
    """

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    label: str = Field(..., description="数值含义（如：电价上浮幅度）")
    value: float = Field(..., description="数值")
    unit: str = Field(..., description="单位（% / 元/kg / GW …）")
    caliber: str = Field(..., description="口径：相对什么基准、什么范围（无口径概念填 not_applicable）")
    evidence_id: str = Field(..., description="数字出处，E 前缀证据 id，禁止无出处的数字")

    @field_validator("evidence_id")
    @classmethod
    def _check_evidence_id(cls, v: str) -> str:
        if not re.fullmatch(r"E[0-9]+", v):
            raise ValueError(f"EventNumber.evidence_id 必须为 E 前缀证据 id，收到: {v!r}")
        return v


class EventCard(BaseModel):
    """事件卡：S0 产出，自然语言→结构化事件卡，全链的输入源头。

    certainty 与 reversibility 直接喂 S1 置信度规则与 S7 边界声明——
    "已强制生效"的政策可以给窄区间，"仅倡议"必须宽区间+低置信度。
    """

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    id: str = Field(..., pattern=r"EV[0-9]+", description="事件号，EV 前缀递增（如 EV001）")
    title: str = Field(..., description="事件标题")
    event_type: str = Field(
        ...,
        description="事件类型（政策发布/价格变动/产能变动/技术突破/自然灾害…开放词表，§10-3 待拍板）",
    )
    description: str = Field(..., description="事件描述（原话摘录+背景）")
    occurred_at: date = Field(..., description="事件时点")
    announced_at: date = Field(..., description="公告时点（与 occurred 可不同：预告→落地）")
    domain: str = Field(..., description="所属产业域（如 pv，对应 L1/chains/<domain>.yaml）")
    scope: str = Field(..., description="波及范围（全国/区域/单一企业，开放词表）")
    certainty: Certainty = Field(..., description="announced 已公告 / effective 已生效 / enforced 强制执行")
    reversibility: Reversibility = Field(..., description="可逆性：high / mid / low")
    source_ids: list[str] = Field(
        ...,
        min_length=1,
        description="事件本身的来源证据 E-id 列表；v1.1 起至少一条（全链源头禁止零证据）",
    )
    key_numbers: list[EventNumber] = Field(default_factory=list, description="事件携带的关键数值")
    parse_claims: list[Claim] = Field(default_factory=list, description="S0 解析产出的陈述（全部标 fact）")

    @field_validator("id")
    @classmethod
    def _check_id(cls, v: str) -> str:
        if not re.fullmatch(r"EV[0-9]+", v):
            raise ValueError(f"EventCard.id 必须形如 'EV001'（EV+数字），收到: {v!r}")
        return v

    @field_validator("source_ids")
    @classmethod
    def _check_source_ids(cls, v: list[str]) -> list[str]:
        for eid in v:
            if not re.fullmatch(r"E[0-9]+", eid):
                raise ValueError(f"source_ids 的元素必须为 E 前缀证据 id，收到: {eid!r}")
        return v

    @model_validator(mode="after")
    def _check_time_order(self) -> "EventCard":
        """结构性校验：公告不晚于事件时点（预告可早于落地，但不能反过来）。

        注意语义：announced_at 描述的是"公告/发布时点"，
        允许早于 occurred_at（先公告后生效），
        也允许等于（当期即生效）；
        唯一非法的是公告晚于事件发生（时间倒置）。
        """
        if self.announced_at > self.occurred_at:
            raise ValueError(
                f"announced_at({self.announced_at}) 晚于 occurred_at({self.occurred_at})："
                "公告不能晚于事件时点（预告→落地顺序倒置）"
            )
        return self

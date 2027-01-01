"""L0/claim.py — L0 陈述单元契约（v1.1，2026-09-15 修复版）

实现《L0契约设计.md》§3。两个结构：

- Claim        陈述单元：三标是数据字段不是渲染标签（CL 前缀），全链产出，S7 汇总
- CounterView  反方观点：关联正方 Claim，S3 强制采集，S6 检验吸收（第六章数据来源）

结构性约束（本层允许）：id 前缀格式、step 取值域 S0-S7、
evidence_ids 元素 E 前缀、disposition 封闭词表、CounterView 证据非空。

业务判断（不进本层，L6 断言实现——L0 只保证字段在）：
- fact 空 evidence_ids          → 不合规（S6 断言）；
- inference 空方法挂载          → 退化为 LLM 拍脑袋，打回（method_ref 为空且无
                                  关联测算/传导结构时）；
- opinion 空 evidence_ids       → 允许（S7 强制要求章节存在，而非证据存在）。
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from L0.enums import ClaimType, Confidence

__all__ = ["Claim", "CounterView"]

_STEP_RE = re.compile(r"S[0-7]")
_EID_RE = re.compile(r"E[0-9]+")


class Claim(BaseModel):
    """陈述单元：全链每条结论性输出的最小载体。

    三标（claim_type）从 S0 开始就是字段——S6 才能自动断言
    "存在未标注陈述=不合规"，而不是靠人检查。
    """

    model_config = ConfigDict(extra="forbid")

    id: str = Field(..., pattern=r"CL[0-9]+", description="陈述号，CL 前缀递增（如 CL001）")
    text: str = Field(..., description="陈述文本")
    claim_type: ClaimType = Field(..., description="三标：fact 事实 / inference 推论 / opinion 观点")
    evidence_ids: list[str] = Field(
        ..., description="引用的证据 E-id 列表；是否允许为空按 claim_type 分规则（L6 断言）"
    )
    step: str = Field(..., description="产生于哪步（S0…S7）")
    confidence: Confidence | None = Field(
        None, description="推论/观点的置信度；事实可不填"
    )
    method_ref: str | None = Field(
        None,
        description=(
            "方法/判据出处（如 skill:pass_through、Q001、CP003）。"
            "inference 类 Claim 靠它避免退化为 LLM 拍脑袋；"
            "关联结构（QuantResult/ConductionPath）已可追溯时可留空，L6 裁决"
        ),
    )

    @field_validator("id")
    @classmethod
    def _check_id(cls, v: str) -> str:
        if not re.fullmatch(r"CL[0-9]+", v):
            raise ValueError(f"Claim.id 必须形如 'CL001'（CL+数字），收到: {v!r}")
        return v

    @field_validator("evidence_ids")
    @classmethod
    def _check_evidence_ids(cls, v: list[str]) -> list[str]:
        for eid in v:
            if not _EID_RE.fullmatch(eid):
                raise ValueError(f"evidence_ids 的元素必须为 E 前缀证据 id，收到: {eid!r}")
        return v

    @field_validator("step")
    @classmethod
    def _check_step(cls, v: str) -> str:
        if not _STEP_RE.fullmatch(v):
            raise ValueError(f"step 必须为 S0…S7，收到: {v!r}")
        return v


class CounterView(BaseModel):
    """反方观点：与正方 Claim 一一关联，第六章"反方观点与风险"的数据来源。

    反方也须有证据（S3 强制采集）——无证据的反方观点不成立，
    故 evidence_ids 结构上即要求非空（这是设计稿明确写死的约束）。
    disposition 三态对应 S6 集中终审"反方证据吸收"校验项。
    """

    model_config = ConfigDict(extra="forbid")

    claim_id: str = Field(..., pattern=r"CL[0-9]+", description="关联的正方 Claim（CL 前缀 id）")
    view: str = Field(..., description="反方陈述")
    evidence_ids: list[str] = Field(
        ..., min_length=1, description="反方证据 E-id，至少一条（S3 强制采集）"
    )
    disposition: Literal["absorbed", "rejected_with_reason", "open"] = Field(
        ...,
        description=(
            "处理结果：absorbed 已吸收进结论 / rejected_with_reason 有理由驳回 / "
            "open 保留分歧并列展示（不选边）"
        ),
    )

    @field_validator("evidence_ids")
    @classmethod
    def _check_evidence_ids(cls, v: list[str]) -> list[str]:
        for eid in v:
            if not _EID_RE.fullmatch(eid):
                raise ValueError(f"evidence_ids 的元素必须为 E 前缀证据 id，收到: {eid!r}")
        return v

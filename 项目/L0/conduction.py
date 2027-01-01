"""L0/conduction.py — L0 传导矩阵契约（v1.1，2026-09-15 修复版）

实现《L0契约设计.md》§6。四个结构：

- ConductionPath     传导路径（矩阵单行）：S4 三维展开的最小单元（CP 前缀）
- FeedbackLoop       反馈环：skills/feedback_loop 产出（FB 前缀）
- FirmImpact         企业影响：层级维产出，S5 深化（无独立前缀，firm_id 主键）
- ConductionMatrix   容器：S4 产出，S5/S7 消费

结构性约束（本层允许）：id 前缀格式、shock_id/claim_id 引用前缀、
path 环节序列非空且去重、cost_curve_percentile ∈ [0,1]、
block_reason 与 is_blocked 联动（is_blocked=False 时必须为 None）、
FeedbackLoop.path 首尾闭合（v1.1）、
block_points 与 paths[].is_blocked 全量一致（v1.1）、
loops 内 FB-id 不重复（v1.1）、float 字段拒绝 NaN/Inf（v1.1）。

业务判断（不进本层）：
- "同一 horizon 下不同路径方向矛盾是否合理"  → L6 逻辑闭环校验（有受益须有受损，
  "全链条共赢"=可疑）——不同 horizon 方向相反是合法数据，禁止在 L0 抹平；
- "intensity 档位判得对不对"                  → Skill 规则化打分（读 L1 阈值）；
- "financial_endurance 分数怎么算"             → skills/firm_heterogeneity（打分规则）；
- "FeedbackLoop 是否真的成立"                  → L6 抽查 + S4 依据检查。
"""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from L0.enums import (
    AnalysisLevel,
    Direction,
    Horizon,
    ImpactSign,
    Intensity,
    FeedbackType,
)

__all__ = ["ConductionPath", "FeedbackLoop", "FirmImpact", "ConductionMatrix"]


class ConductionPath(BaseModel):
    """传导路径：方向×时间×层级 三维展开后的单行。

    sign 按 horizon 分行存储——同一冲击短长期方向相反是合法数据，
    不允许用一行"综合结论"把它抹平。
    """

    model_config = ConfigDict(extra="forbid")

    id: str = Field(..., description="路径号，CP 前缀递增（如 CP001）")
    shock_id: str = Field(..., description="源冲击 SH 前缀 id")
    path: list[str] = Field(
        ...,
        min_length=1,
        description="环节序列（如 [seg_polysilicon, seg_wafer, seg_cell]，元素为 chains 拓扑环节 id）",
    )
    direction: Direction = Field(..., description="cost_push 成本推动 / demand_pull 需求拉动 / substitution 替代")
    horizon: Horizon = Field(..., description="short 0-3月 / mid 3-18月 / long 18月+")
    level: AnalysisLevel = Field(..., description="segment 环节级 / firm 企业级")
    sign: ImpactSign = Field(..., description="对路径末端环节的影响方向（含 mixed/uncertain）")
    intensity: Intensity = Field(..., description="强度档位 high/mid/low（打分规则在 Skill）")
    intensity_basis: str = Field(..., description="强度依据（引用什么判据/参数，如 bargaining_power 判据清单）")
    is_blocked: bool = Field(..., description="是否阻断点（低价环节无法转嫁等）")
    block_reason: str | None = Field(None, description="阻断原因；is_blocked=False 时必须为 None")
    evidence_ids: list[str] = Field(..., description="依据，E 前缀证据 id 列表")
    claim_id: str | None = Field(None, description="对应的推论 Claim（CL 前缀 id）")

    @field_validator("id")
    @classmethod
    def _check_id(cls, v: str) -> str:
        if not re.fullmatch(r"CP[0-9]+", v):
            raise ValueError(f"ConductionPath.id 必须形如 'CP001'（CP+数字），收到: {v!r}")
        return v

    @field_validator("shock_id")
    @classmethod
    def _check_shock_id(cls, v: str) -> str:
        if not re.fullmatch(r"SH[0-9]+", v):
            raise ValueError(f"ConductionPath.shock_id 必须为 SH 前缀冲击 id，收到: {v!r}")
        return v

    @field_validator("path")
    @classmethod
    def _check_path(cls, v: list[str]) -> list[str]:
        if len(set(v)) != len(v):
            raise ValueError(f"path 环节序列存在重复（环回路径请用 FeedbackLoop 表达）: {v!r}")
        return v

    @field_validator("claim_id")
    @classmethod
    def _check_claim_id(cls, v: str | None) -> str | None:
        if v is not None and not re.fullmatch(r"CL[0-9]+", v):
            raise ValueError(f"claim_id 必须为 CL 前缀陈述 id，收到: {v!r}")
        return v

    @field_validator("evidence_ids")
    @classmethod
    def _check_evidence_ids(cls, v: list[str]) -> list[str]:
        for eid in v:
            if not re.fullmatch(r"E[0-9]+", eid):
                raise ValueError(f"evidence_ids 的元素必须为 E 前缀证据 id，收到: {eid!r}")
        return v

    @model_validator(mode="after")
    def _check_block_consistency(self) -> "ConductionPath":
        """结构性校验：阻断标记与阻断原因联动。"""
        if self.is_blocked and not self.block_reason:
            raise ValueError("is_blocked=True 时必须给出 block_reason")
        if not self.is_blocked and self.block_reason is not None:
            raise ValueError("is_blocked=False 时 block_reason 必须为 None")
        return self


class FeedbackLoop(BaseModel):
    """反馈环：需求反噬 / 供给反噬 / 替代反噬，找自我瓦解条件（缺陷①的解法）。

    path 含回边（序列首尾相接成环），与 ConductionPath 的单向无环约束互补。
    v1.1：闭合性从 docstring 承诺升级为结构校验（path[0] == path[-1]）。
    """

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    id: str = Field(..., pattern=r"FB[0-9]+", description="反馈环号，FB 前缀递增（如 FB001）")
    loop_type: FeedbackType = Field(..., description="demand_backlash / supply_backlash / substitution_backlash")
    path: list[str] = Field(
        ...,
        min_length=2,
        description="环节序列（含回边，如 [seg_wafer, seg_station, seg_wafer]，首尾衔接成环）",
    )
    trigger_condition: str = Field(..., description="触发条件（如：组件价格涨幅超过终端可承受阈值）")
    time_lag: Horizon = Field(..., description="预计时滞档位")
    strength: Intensity = Field(..., description="环强度 high/mid/low")
    self_dissolving: bool = Field(
        ..., description="是否自我瓦解条件（True=该受益结论可能被本环瓦解）"
    )
    evidence_ids: list[str] = Field(..., description="依据，E 前缀证据 id 列表")

    @field_validator("evidence_ids")
    @classmethod
    def _check_evidence_ids(cls, v: list[str]) -> list[str]:
        for eid in v:
            if not re.fullmatch(r"E[0-9]+", eid):
                raise ValueError(f"evidence_ids 的元素必须为 E 前缀证据 id，收到: {eid!r}")
        return v

    @model_validator(mode="after")
    def _check_loop_closed(self) -> "FeedbackLoop":
        """结构性校验（v1.1）：环必须闭合——首环节 == 末环节，否则不是环而是路径。"""
        if self.path[0] != self.path[-1]:
            raise ValueError(
                f"FeedbackLoop.path 必须首尾闭合（path[0]==path[-1]），"
                f"收到: {self.path!r}（开放式序列请用 ConductionPath 表达）"
            )
        return self


class FirmImpact(BaseModel):
    """企业影响：环节结论落到企业（缺陷⑥的解法）。

    一体化企业的内部传导≠市场传导，环节结论直接套会出方向性错误——
    net_sign 已是垂直一体化对冲后的净值。
    financial_endurance 打分规则在 skills/firm_heterogeneity（§10-2 已拍板：
    结构按完整三指标定义，实现期 MVP 可裁剪为两指标简化版）。
    """

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    firm_id: str = Field(..., description="企业标识（如 firm_tcl_greenenergy，对应语料库主体表）")
    firm_name: str = Field(..., description="企业名")
    exposure_segment: list[str] = Field(
        ..., min_length=1, description="布局环节列表（chains 拓扑环节 id）"
    )
    net_sign: ImpactSign = Field(..., description="净方向（一体化对冲后的净值）")
    cost_curve_percentile: float | None = Field(
        None,
        ge=0.0,
        le=1.0,
        description="成本曲线分位（0-1，0=成本最低；决策赛段再补，MVP 可为 None）",
    )
    vertical_integration_hedge: str | None = Field(
        None, description="一体化对冲描述（内部交易抵消多少）"
    )
    financial_endurance: float | None = Field(
        None, description="财务耐力打分（货币资金/有息负债/资产负债率合成，规则在 Skill）"
    )
    tier: str = Field(
        ...,
        description="梯队（受益 / 受损 / 分化，第五章'分梯队'依据；取值域由 S4/S5 词表约束）",
    )
    evidence_ids: list[str] = Field(..., description="依据，E 前缀证据 id 列表")

    @field_validator("evidence_ids")
    @classmethod
    def _check_evidence_ids(cls, v: list[str]) -> list[str]:
        for eid in v:
            if not re.fullmatch(r"E[0-9]+", eid):
                raise ValueError(f"evidence_ids 的元素必须为 E 前缀证据 id，收到: {eid!r}")
        return v


class ConductionMatrix(BaseModel):
    """传导矩阵容器：一次冲击的三维展开全量结果。

    block_points 引用 paths 内的 CP-id（结构级校验保证引用一致性）；
    FirmImpact 不挂在本容器——企业影响由 S4 层级维产出、S5 深化后
    直接进 Context，避免双重归属。
    """

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    shock_id: str = Field(..., pattern=r"SH[0-9]+", description="源冲击 SH 前缀 id")
    paths: list[ConductionPath] = Field(
        ..., min_length=1, description="三维展开的路径集合（方向×时间×层级各维度分行）"
    )
    loops: list[FeedbackLoop] = Field(default_factory=list, description="反馈环清单")
    block_points: list[str] = Field(
        default_factory=list,
        description="阻断点 CP-id 清单；v1.1 起必须与 paths[].is_blocked=True 的集合完全一致（派生冗余，双写校验）",
    )

    @model_validator(mode="after")
    def _check_refs(self) -> "ConductionMatrix":
        """结构性校验：引用一致性（v1.1 修复三处）。

        - block_points 引用的 CP-id 必须真实存在于 paths（原有）；
        - paths 的 CP-id 不重复（原有）；
        - 每条 path 的 shock_id 与矩阵一致（原有）；
        - loops 的 FB-id 不重复（v1.1：原校验为永假死代码，从未生效）；
        - block_points 必须与 is_blocked=True 的路径集合完全一致（v1.1：
          消除双写矛盾——单改任一方都会被此校验拦下）。
        """
        path_ids = {p.id for p in self.paths}
        for cp in self.block_points:
            if cp not in path_ids:
                raise ValueError(
                    f"block_points 引用了不存在的传导路径 id: {cp!r}（paths 内仅有 {sorted(path_ids)}）"
                )
        if len(path_ids) != len(self.paths):
            raise ValueError("paths 内存在重复的 CP-id")
        if len({l.id for l in self.loops}) != len(self.loops):
            raise ValueError("loops 内存在重复的 FB-id（v1.1 校验生效）")
        blocked_actual = {p.id for p in self.paths if p.is_blocked}
        if set(self.block_points) != blocked_actual:
            raise ValueError(
                f"block_points({sorted(self.block_points)}) 与 is_blocked=True 的路径集合"
                f"({sorted(blocked_actual)}) 不一致：阻断标记是同一事实的双写，必须全量一致"
            )
        for p in self.paths:
            if p.shock_id != self.shock_id:
                raise ValueError(
                    f"path {p.id} 的 shock_id({p.shock_id}) 与矩阵 shock_id({self.shock_id}) 不一致"
                )
        return self

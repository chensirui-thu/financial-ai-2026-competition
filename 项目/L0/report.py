"""L0/report.py — L0 报告契约（v1.1，2026-09-15 修复版）

实现《L0契约设计.md》§8。三个结构：

- Chapter      章节：八章结构的单章（no 1-8，标题固定）
- Report       报告本体：S7 产出，renderer（模块4）消费
- ReportBundle 归档包：一次运行的完整可渲染快照，模块4 视频演示数据源

结构性约束（本层允许）：event_id 引用前缀、章节数量=8、
章号 1-8 不重不漏、chapters 非空、
ReportBundle.evidences 内 E-id 不重复且与 report 引用闭包一致（v1.1）。

业务判断（不进本层，S7 出口断言 / L6 实现——L0 只保证结构在）：
- 第六章反方观点非空（S3 强制采集 → S6 吸收检查）；
- 第八章数据缺口清单：有缺口必须列出，无缺口必须显式声明"无缺口"；
- 存在未标注三标的陈述 → 不合规（Claim 结构已保证字段在）；
- 关键结论必须有 A 级证据支撑。
"""

from __future__ import annotations

import re
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from L0.claim import Claim, CounterView
from L0.conduction import ConductionMatrix
from L0.evidence import DataGap, Evidence
from L0.event import EventCard
from L0.quant import QuantResult
from L0.shock import ShockVector

__all__ = ["Chapter", "Report", "ReportBundle"]

#: 八章固定标题（与架构文档 §3.9 一字不差，renderer 依此映射）
CHAPTER_TITLES: dict[int, str] = {
    1: "事件摘要与核心结论",
    2: "冲击定位与图谱视图",
    3: "三维传导路径",
    4: "量化测算",
    5: "企业影响评估",
    6: "反方观点与风险",
    7: "适用边界声明",
    8: "证据清单与数据缺口",
}


class Chapter(BaseModel):
    """章节：八章结构的单章。

    claims 必须每条带三标（Claim 结构保证）；第六章 counter_views
    强制非空、第八章 data_gaps 强制非空或显式"无缺口"声明——
    这两条是 S7 出口断言，L0 不重复实现。
    """

    model_config = ConfigDict(extra="forbid")

    no: int = Field(..., ge=1, le=8, description="章号 1-8")
    title: str = Field(..., description="章节标题（固定八章名，见 CHAPTER_TITLES）")
    claims: list[Claim] = Field(..., description="本章陈述（每条自带三标与证据引用）")
    counter_views: list[CounterView] = Field(
        default_factory=list, description="反方观点（第六章强制非空——S7 断言）"
    )
    data_gaps: list[DataGap] = Field(
        default_factory=list, description="数据缺口（第八章强制非空或显式无缺口声明——S7 断言）"
    )

    @model_validator(mode="after")
    def _check_title_match(self) -> "Chapter":
        """结构性校验：章标题与固定八章名一致（防章节被悄悄改名/错位）。"""
        expected = CHAPTER_TITLES.get(self.no)
        if expected is None:
            raise ValueError(f"章号必须在 1-8，收到: {self.no}")
        if self.title != expected:
            raise ValueError(
                f"第 {self.no} 章标题应为 {expected!r}，收到 {self.title!r}（八章结构固定，不可改名错位）"
            )
        return self


class Report(BaseModel):
    """报告本体：S7 组装的八章结构，renderer 的唯一输入。

    chapters 数量=8 且章号不重不漏是结构级约束（契约冻结的一部分）；
    各章内容合规性（反方非空等）是 S7 出口断言的活。
    """

    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(..., pattern=r"EV[0-9]+", description="源事件 EV 前缀 id")
    title: str = Field(..., description="报告标题")
    overall_conclusion: str = Field(..., description="核心结论（含置信度声明）")
    chapters: list[Chapter] = Field(..., description="八章，数量=8、章号 1-8 不重不漏")
    generated_at: datetime = Field(..., description="生成时间（显式传入，不取隐式当前时间）")

    @field_validator("event_id")
    @classmethod
    def _check_event_id(cls, v: str) -> str:
        if not re.fullmatch(r"EV[0-9]+", v):
            raise ValueError(f"Report.event_id 必须为 EV 前缀事件 id，收到: {v!r}")
        return v

    @model_validator(mode="after")
    def _check_chapters(self) -> "Report":
        nos = [c.no for c in self.chapters]
        if len(nos) != 8:
            raise ValueError(f"chapters 必须恰好 8 章，收到 {len(nos)} 章")
        if sorted(nos) != list(range(1, 9)):
            raise ValueError(f"章号必须 1-8 不重不漏，收到: {sorted(nos)}")
        return self


class ReportBundle(BaseModel):
    """归档包：一次运行的完整可渲染快照。

    renderer 不该自己到处收数据；ReportBundle 让模块4 一次拿全。
    failed_checks 如实记录 S6 未通过且超回退预算的校验项——
    "该结论未通过校验"写进报告比硬凑结论专业得多。
    """

    model_config = ConfigDict(extra="forbid")

    report: Report = Field(..., description="报告本体")
    event_card: EventCard = Field(..., description="源事件卡")
    shock_vectors: list[ShockVector] = Field(..., description="全部冲击向量")
    evidences: list[Evidence] = Field(..., description="全部引用证据（S7 图式组装）")
    conduction: list[ConductionMatrix] = Field(..., description="传导矩阵容器集合")
    quant_results: list[QuantResult] = Field(..., description="全部测算结果")
    failed_checks: list[str] = Field(
        default_factory=list,
        description="S6 未通过且超回退预算的校验项（如实声明，渲染进报告）",
    )
    trace_file: str = Field(..., description="trace.jsonl 路径（复现入口）")

    @model_validator(mode="after")
    def _check_ref_consistency(self) -> "ReportBundle":
        """结构性校验（v1.1 扩充）：事件一致性 + 证据清单去重 + 引用闭包。

        - report.event_id 与 event_card.id 一致（原有）；
        - evidences 内 E-id 不重复（v1.1）；
        - 报告八章引用的全部 E-id（Claim.evidence_ids / CounterView.evidence_ids）
          必须能在 evidences 清单中找到（v1.1：防"引用了不在证据清单里的证据"）。
        """
        if self.report.event_id != self.event_card.id:
            raise ValueError(
                f"Report.event_id({self.report.event_id}) 与 EventCard.id({self.event_card.id}) 不一致"
            )
        ev_ids = [e.id for e in self.evidences]
        if len(set(ev_ids)) != len(ev_ids):
            dupes = sorted({i for i in ev_ids if ev_ids.count(i) > 1})
            raise ValueError(f"evidences 内存在重复的 E-id: {dupes}")
        ev_id_set = set(ev_ids)
        for ch in self.report.chapters:
            for cl in ch.claims:
                for eid in cl.evidence_ids:
                    if eid not in ev_id_set:
                        raise ValueError(
                            f"第 {ch.no} 章 Claim {cl.id} 引用的证据 {eid!r} 不在 evidences 清单中"
                        )
            for cv in ch.counter_views:
                for eid in cv.evidence_ids:
                    if eid not in ev_id_set:
                        raise ValueError(
                            f"第 {ch.no} 章反方观点（关联 {cv.claim_id}）引用的证据 {eid!r} 不在 evidences 清单中"
                        )
        return self

# -*- coding: utf-8 -*-
"""tools/l1_intake/schemas.py — L1 数据充入器 · 数据结构

核心数据流（均为纯数据结构，无副作用）：

    Candidate（候选）──validate──> ValidationReport（门结果）
                     ──adjudicate──> Verdict（自动分级裁决）
                     ──apply──> L1/params 写回 + 证据台账 + 审计日志

纪律（与项目"未校准拒绝计算"同源）：
1. 每个候选必须带完整证据链（file / sha256 / page / quote），
   原文回链是防幻觉硬防线——"数据必须从来源中提取"的代码落点；
2. 候选不直接写文件：先过门、再分级、后写回，全程可审计；
3. 分级全自动（多源一致 / 证据级别规则），机器判不了的才进异常队列——
   "大比例自动化，人只接例外"。

与 L0 / L2 的关系：
- target_key 拼键规则与 L0 ParamUsage / L2 ChainQuery 严格一致
  （edge: / segment: / loop: 三种前缀）；
- planned_status 取值与 L0 ParamStatus 枚举一致（str 承运，apply 时转枚举）；
- source_level 取值与 L0 EvidenceLevel 一致（A 一手 / B 定期报告与统计 / C 研报媒体）。
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from enum import Enum

__all__ = [
    "GateStatus",
    "GateResult",
    "SourceRef",
    "Candidate",
    "ValidationReport",
    "VerdictAction",
    "Verdict",
]


class GateStatus(str, Enum):
    """单道校验门的三态：无规则可查时 SKIP（如实标注，不静默放水）。"""

    PASS = "pass"
    FAIL = "fail"
    SKIP = "skip"


@dataclass(frozen=True)
class GateResult:
    """单道门的判定结果。

    gate 名：schema/backlink/derivation/caliber/key/range/unit。
    """

    gate: str
    status: GateStatus
    detail: str = ""


@dataclass(frozen=True)
class SourceRef:
    """来源锚点——候选的"证据身份证"。

    file        来源快照文件名（如 corpus/snapshots/xxx_annual_2025.pdf）
    sha256      快照哈希（64 位 hex；空串=未注册，schema 门会提示补，
                非空但格式不对则拒收）
    page        页码（PDF 从 1 起；无页概念的数据源为 None）
    quote       原文摘录（必填——回链锚点，必须逐字来自原文）
    source_level 证据级别 A/B/C（与 L0 EvidenceLevel 对齐）
    kind        采集通道（多模态输入设计）：
                  text   = PDF 文本层直接提取（默认）
                  ocr    = 扫描件/图片经本地 OCR 得到文本
                  vision = 多模态模型直读渲染图（无可靠文本层时）
    render_path 页面/图片渲染文件路径（图像证据锚点——vision 通道必填，
                人工复核时对着图核数；ocr/text 通道可空）
    """

    file: str = ""
    sha256: str = ""
    page: int | None = None
    quote: str = ""
    source_level: str = ""
    kind: str = "text"
    render_path: str = ""


@dataclass(frozen=True)
class Candidate:
    """一条待充入的候选数据。

    target_key / value / caliber / as_of / source 为必填五件。
    value_raw：直接抄录时必填（原文数字串——回链锚点）；
    推算候选可空——原料在 derivation_inputs（逐个回链）。
    derivation / derivation_inputs：2026-09-21 放开——LLM 可做简易推算
    （扣减/加总等），但必须给出算式（小数制）与用到的原文数字串；
    Python 复算验证（derivation 门）+ 原料回链（backlink 门）双重兜底。
    extractor_confidence 仅为 LLM 自评，用于组内代表选取与排序展示，
    **不参与分级判定**——分级看证据级别与多源一致性，不看模型自信度。
    """

    target_key: str
    value: float
    value_raw: str          # 原文数字串（"55.2%"）；推算候选可为空
    caliber: str            # 拟写入口径（须命中 glossary 词条或 not_applicable）
    as_of: str              # 数据时点（ISO 日期字符串）
    source: SourceRef = field(default_factory=SourceRef)
    unit: str = ""
    note: str = ""          # 换算/上下文备注（如 "原文为‰，已换算"）
    derivation: str = ""    # 推算算式（小数制；如 "1 - 0.65 - 0.08"）
    derivation_inputs: tuple[str, ...] = ()  # 算式原料（原文数字串，逐个回链）
    extractor_confidence: float = 0.5
    cand_id: str = ""

    def __post_init__(self) -> None:
        if not self.cand_id:
            object.__setattr__(self, "cand_id", uuid.uuid4().hex[:8])

    @property
    def is_derived(self) -> bool:
        """是否推算候选（带算式）。"""
        return bool(self.derivation)

    @property
    def param_name(self) -> str:
        """target_key 末段的参数名（如 cost_share）。"""
        return self.target_key.rsplit(".", 1)[-1]

    @property
    def source_file(self) -> str:
        return self.source.file


@dataclass(frozen=True)
class ValidationReport:
    """一条候选过五门的结果快照。"""

    candidate: Candidate
    gates: tuple[GateResult, ...] = ()

    @property
    def failed(self) -> tuple[GateResult, ...]:
        return tuple(g for g in self.gates if g.status is GateStatus.FAIL)

    @property
    def ok(self) -> bool:
        return not self.failed

    def gate(self, name: str) -> GateResult | None:
        for g in self.gates:
            if g.gate == name:
                return g
        return None


class VerdictAction(str, Enum):
    """自动分级裁决的四种去向。"""

    AUTO_CALIBRATED = "auto_calibrated"  # 自动入库：标 calibrated
    AUTO_PRIOR = "auto_prior"            # 自动入库：标 prior_uncalibrated（弱源）
    EXCEPTION = "exception"              # 异常队列：人只处理这一类
    REJECT = "reject"                    # 拒收：结构性错误/疑似幻觉，记录原因


@dataclass(frozen=True)
class Verdict:
    """apply 阶段的一条执行指令。

    candidate       组内代表候选（多源组取自评置信度最高者）
    cand_ids        涉及的全部候选 id（多源组>1）
    sources         涉及的全部来源锚点（apply 登记证据台账用；按
                    文件+页+摘录去重）——多源一致时全部来源都进台账
    agreed_value    多源一致时的中位数（AUTO_* 动作携带；否则 None）
    planned_status  拟写入的 ParamStatus 字符串（AUTO_* 携带；否则 None）
    """

    candidate: Candidate
    action: VerdictAction
    note: str = ""
    cand_ids: tuple[str, ...] = ()
    agreed_value: float | None = None
    planned_status: str | None = None
    sources: tuple[SourceRef, ...] = ()

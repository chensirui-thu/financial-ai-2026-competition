"""L0/ — L0 契约层（数据格式宪法）。

只定结构、不含业务判断（结构性校验除外：类型/枚举/区间上下限）。
任何层都可读 L0；L0 不 import 任何业务模块。

当前已冻结：全部 8 个契约文件（2026-09-15 v1）——
enums / evidence / claim / event / shock / conduction / quant / report。
L0 契约层完成，可导出 JSON Schema 供模块3/4 对接（见设计稿 §9）。
"""

from L0.enums import (
    AnalysisLevel,
    Certainty,
    ClaimType,
    Confidence,
    Direction,
    EvidenceLevel,
    FeedbackType,
    Horizon,
    ImpactSign,
    Intensity,
    L0Enum,
    ParamStatus,
    QuantMethod,
    Reversibility,
    ShockPath,
    ShockType,
)
from L0.evidence import DataGap, Evidence, EvidenceRequest
from L0.claim import Claim, CounterView
from L0.event import EventCard, EventNumber
from L0.shock import ShockVector, UnquantifiablePart
from L0.conduction import (
    ConductionMatrix,
    ConductionPath,
    FeedbackLoop,
    FirmImpact,
)
from L0.quant import Baseline, ParamUsage, QuantResult
from L0.report import CHAPTER_TITLES, Chapter, Report, ReportBundle

__all__ = [
    "L0Enum",
    "Certainty",
    "Reversibility",
    "ClaimType",
    "EvidenceLevel",
    "ShockType",
    "ShockPath",
    "Direction",
    "Horizon",
    "AnalysisLevel",
    "ImpactSign",
    "Intensity",
    "FeedbackType",
    "ParamStatus",
    "QuantMethod",
    "Confidence",
    "Evidence",
    "EvidenceRequest",
    "DataGap",
    "Claim",
    "CounterView",
    "EventCard",
    "EventNumber",
    "ShockVector",
    "UnquantifiablePart",
    "ConductionPath",
    "FeedbackLoop",
    "FirmImpact",
    "ConductionMatrix",
    "QuantResult",
    "ParamUsage",
    "Baseline",
    "Chapter",
    "Report",
    "ReportBundle",
    "CHAPTER_TITLES",
]

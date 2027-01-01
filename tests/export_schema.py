"""tests/export_schema.py — L0 契约层收尾动作（设计稿 §9）

1. 全包导入自检：L0 包级出口 36 个符号全部可导入；
2. JSON Schema 导出：全部契约模型 → docs/L0_schema/（模块3/4 对接说明书，
   也是"契约冻结"的物证——schema 有 diff 就是契约变更，需走评审）。
包位置：项目/L0/（2026-09-15 由 contracts/ 更名，import 名 L0）。
"""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "项目"))

import L0
from L0 import (
    Baseline,
    Chapter,
    Claim,
    ConductionMatrix,
    ConductionPath,
    CounterView,
    DataGap,
    EventCard,
    EventNumber,
    Evidence,
    EvidenceRequest,
    FeedbackLoop,
    FirmImpact,
    ParamUsage,
    QuantResult,
    Report,
    ReportBundle,
    ShockVector,
    UnquantifiablePart,
)

MODELS = {
    "evidence": [Evidence, EvidenceRequest, DataGap],
    "claim": [Claim, CounterView],
    "event": [EventCard, EventNumber],
    "shock": [ShockVector, UnquantifiablePart],
    "conduction": [ConductionPath, FeedbackLoop, FirmImpact, ConductionMatrix],
    "quant": [QuantResult, ParamUsage, Baseline],
    "report": [Chapter, Report, ReportBundle],
}

def main() -> int:
    expected_exports = {
        "L0Enum", "Certainty", "Reversibility", "ClaimType", "EvidenceLevel",
        "ShockType", "ShockPath", "Direction", "Horizon", "AnalysisLevel",
        "ImpactSign", "Intensity", "FeedbackType", "ParamStatus", "QuantMethod",
        "Confidence", "Evidence", "EvidenceRequest", "DataGap", "Claim",
        "CounterView", "EventCard", "EventNumber", "ShockVector",
        "UnquantifiablePart", "ConductionPath", "FeedbackLoop", "FirmImpact",
        "ConductionMatrix", "QuantResult", "ParamUsage", "Baseline", "Chapter",
        "Report", "ReportBundle", "CHAPTER_TITLES",
    }
    actual = set(L0.__all__)
    missing, extra = expected_exports - actual, actual - expected_exports
    assert not missing and not extra, f"导出口不对称: 缺 {missing} / 多 {extra}"
    print(f"PASS 包级导出 {len(actual)} 个符号完整")

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out_dir = os.path.join(root, "docs", "L0_schema")
    os.makedirs(out_dir, exist_ok=True)

    total = 0
    for fname, models in MODELS.items():
        schema = {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "title": f"L0 契约 — {fname}",
            "definitions": {m.__name__: m.model_json_schema() for m in models},
        }
        path = os.path.join(out_dir, f"{fname}.schema.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(schema, f, ensure_ascii=False, indent=2)
        total += len(models)
        print(f"PASS {fname}: {len(models)} 个模型 -> {os.path.relpath(path, root)}")

    print(f"DONE 共导出 {total} 个模型 schema 到 docs/L0_schema/")
    return 0

if __name__ == "__main__":
    sys.exit(main())

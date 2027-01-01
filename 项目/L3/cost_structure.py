"""L3/cost_structure.py — 成本口径归一判据（防"量化错误第一大来源"）

《架构详解与提升版.md》§2.3：口径混用是量化错误的第一大来源。
数字看起来都对，结论全错（完全成本 vs 现金成本差折旧摊销；
含税价 vs 不含税价差 13%）。

本 Skill 的职责不是"换算一切"，而是执法：
1. glossary 命中检查：每个 caliber 必须能解析到词条（机器执法，
   与 test_ontology_glossary 同规则）；
2. 可归一白名单（config cost_structure section）：
   - 含税价 → 不含税价：÷(1+vat)——精确可算；
   - 现金成本 → 营业成本：只能给区间提示（折旧占比是先验，
     强制披露主观性）；
3. 白名单外冲突 → 拒绝计算（宁可炸响，返回 refusal 而非静默换算）。

依赖：L0 / L3._base（读 glossary）/ 标准库。
"""

from __future__ import annotations

from typing import Sequence

from L0.enums import Confidence
from L3._base import (
    SkillResult,
    ConfigError,
    caliber_prefix,
    load_glossary,
)

__all__ = ["align_calibers", "tax_adjust", "NOT_APPLICABLE"]

NOT_APPLICABLE = "not_applicable"


def _resolve(caliber: str, glossary: dict) -> str | None:
    prefix = caliber_prefix(caliber)
    if prefix == NOT_APPLICABLE:
        return NOT_APPLICABLE
    entry = glossary.get(prefix)
    return entry["term_id"] if entry else None


def align_calibers(
    calibers: Sequence[str],
    target: str,
    l1_root: str,
    thresholds: dict | None = None,
) -> SkillResult:
    """口径一致性执法：检查一批 caliber 能否与目标口径共存/换算。

    参数
    ----
    calibers : 待检查口径列表（来自 params / Evidence / 价格序列）
    target   : 测算目标口径（如 'operating_cost'——营业成本口径）

    返回 result：{"ok": bool, "offenders": [...], "convertible": [...],
                  "term_ids": {...}}——offenders 非空即拒绝测算。
    """
    glossary = load_glossary(l1_root)
    cs_cfg = (thresholds or {}).get("cost_structure") or {}
    vat = float(cs_cfg.get("vat_rate_default", {}).get("value", 0.13))
    dep_share = float(cs_cfg.get("depreciation_share_prior", {}).get("value", 0.15))

    target_id = _resolve(target, glossary)
    if target_id is None:
        raise ConfigError(f"目标口径 {target!r} 无法解析到 glossary 词条")

    offenders: list[str] = []
    convertible: list[dict] = []
    resolved: dict[str, str | None] = {}

    for c in calibers:
        tid = _resolve(c, glossary)
        resolved[c] = tid
        if tid is None:
            offenders.append(f"{c}（无法解析到词条——口径字典外生造词）")
            continue
        if tid == target_id or tid == NOT_APPLICABLE:
            continue
        # 白名单：可归一的两种关系
        if tid == "tax_inclusive_price":
            convertible.append({
                "from": c, "to": target,
                "method": f"÷(1+{vat})（增值税 {vat:.0%}）",
                "precision": "exact",
            })
        elif tid == "cash_cost" and target_id in ("operating_cost", "full_cost"):
            convertible.append({
                "from": c, "to": target,
                "method": f"×(1+折旧摊销占比先验 {dep_share:.0%})",
                "precision": "interval_only",
                "warning": "折旧占比为先验估计（主观），只可作区间提示，禁止点值换算",
            })
        else:
            offenders.append(f"{c}（{tid} ↔ {target_id}：不在可归一白名单）")

    ok = not offenders
    return SkillResult(
        result={
            "ok": ok,
            "offenders": offenders,
            "convertible": convertible,
            "term_ids": resolved,
        },
        formula=(
            "口径执法：glossary 前缀解析 → 命中词条；"
            "可归一白名单（含税÷(1+vat)、现金成本区间提示）；"
            "白名单外拒绝计算"
        ),
        assumptions=(f"目标口径: {target}",),
        evidence_ids=(),
        confidence=Confidence.MID if ok else Confidence.LOW,
        insufficient=() if ok else (f"{len(offenders)} 条口径冲突未解决",),
    )


def tax_adjust(price: float, inclusive: bool, vat: float = 0.13) -> float:
    """含税⇄不含税换算（白名单内精确换算）。"""
    return price / (1 + vat) if inclusive else price * (1 + vat)

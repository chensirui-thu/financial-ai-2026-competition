"""L6/quality_gate.py — 报告质量评分卡（模块1 领走，选题7方法论）— 接口存根

职责：对最终报告打质量分（证据密度/三标覆盖率/缺口透明度等维度），
低于阈值打回——把"报告好不好"从主观印象变成可复现的评分卡。

评分维度（设计已定，权重模块1 实现时校准）：
    evidence_density   证据引用密度（每章 Claim 平均挂证数）
    tri_label_coverage 三标覆盖率（fact/inference/opinion 齐备且用法合规）
    gap_transparency   缺口透明度（有缺口且如实列出 = 加分不扣分）
    boundary_quality   边界声明质量（四类必查是否齐全——消费 L3 boundary_checks）
"""
from __future__ import annotations

from dataclasses import dataclass, field

__all__ = ["QualityScore", "quality_gate"]


@dataclass(frozen=True)
class QualityScore:
    total: float                       # 0-100
    by_dimension: dict = field(default_factory=dict)
    passed: bool = True
    reasons: tuple[str, ...] = ()


def quality_gate(report, threshold: float = 70.0) -> QualityScore:
    """质量评分：低于 threshold 打回（passed=False，附原因）。

    实现注意（模块1）：
    - 各维度评分规则须声明式外置（L1 config 同款纪律：值+依据）；
    - gap_transparency 的"透明加分"规则与竞赛"如实声明"基调一致：
      缺口本身不扣分，隐瞒缺口才扣分。
    """
    raise NotImplementedError("quality_gate 由模块1 实现（选题7方法论）；当前为存根")

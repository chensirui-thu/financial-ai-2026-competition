"""L3/horizon_layer.py — 时间分层判据（缺陷④：静态快照给一个结论=给错误结论）

《架构详解与提升版.md》§3.5 horizon_layer：同一冲击在短/中/长期
分别给方向与强度，**允许相互矛盾**——这是合法数据，禁止抹平。

时间层主导机制（判据规则，各 horizon 的"什么因素说了算"）：
    短期（0-3月）  库存缓冲、长协锁价主导——价格信号未传导
    中期（3-18月） 产能调整、开工率变化主导——供需再平衡
    长期（18月+）  技术替代、格局重构主导——结构变化

本 Skill 的判断职责：
1. 按 horizon 分配主导机制标签（供 S4 生成 ConductionPath 时分行）；
2. 冲击时点 vs 评估时点的时间差 → 适用的 horizon 档位；
3. 检查"方向矛盾"是否真实存在（存在=必须分行输出，不是数据错误）。

依赖：L0 / L3._base / 标准库。
"""

from __future__ import annotations

from typing import Sequence

from L0.enums import Confidence, Horizon, ImpactSign
from L3._base import SkillResult, merge_evidence_ids

__all__ = ["split_by_horizon", "horizon_of_lag", "HORIZON_DRIVERS"]

#: 各时间层主导机制（判据文本，S4 强度依据的锚）
HORIZON_DRIVERS: dict[Horizon, str] = {
    Horizon.SHORT: "库存缓冲、长协锁价主导——价格信号部分被吸收",
    Horizon.MID: "产能调整、开工率变化主导——供需再平衡进行中",
    Horizon.LONG: "技术替代、格局重构主导——结构变化主导",
}

#: 档位边界（月）：short ≤ 3 < mid ≤ 18 < long（与 L0 Horizon 注释一致）
_BOUNDS = {"short": 3, "mid": 18}


def horizon_of_lag(months: float) -> Horizon:
    """时滞（月）→ 时间层档位。"""
    if months <= _BOUNDS["short"]:
        return Horizon.SHORT
    if months <= _BOUNDS["mid"]:
        return Horizon.MID
    return Horizon.LONG


def split_by_horizon(
    signs_by_horizon: Sequence[tuple[Horizon, ImpactSign, str]],
    evidence_ids: Sequence[str] = (),
) -> SkillResult:
    """按时间层分行输出方向，并标记矛盾。

    参数
    ----
    signs_by_horizon : [(horizon, sign, 依据文本)] 每时间层的影响方向
        （由 S4 按各层主导机制分别判断后传入；缺层 = 该层未评估）

    返回 result：{"layers": {...}, "has_contradiction": bool,
                  "contradiction_note": str}
    矛盾处理纪律：短长期方向相反 → has_contradiction=True 且**保留两行**，
    生成"同一结论必须分时间层表述"的提示——禁止综合成一个方向。
    """
    seen: dict[Horizon, tuple[ImpactSign, str]] = {}
    for h, s, basis in signs_by_horizon:
        if h in seen:
            raise ValueError(f"时间层 {h.value} 重复传入（每层一行）")
        seen[h] = (s, basis)

    # 完整性检查（信息项，不拒算）：未评估的层记 insufficient
    missing = [h.value for h in Horizon if h not in seen]

    pos = {s for s, _ in seen.values() if s in (ImpactSign.POSITIVE,)}
    neg = {s for s, _ in seen.values() if s in (ImpactSign.NEGATIVE,)}
    has_contradiction = bool(pos and neg)

    note = ""
    if has_contradiction:
        pos_layers = [h.value for h, (s, _) in seen.items() if s == ImpactSign.POSITIVE]
        neg_layers = [h.value for h, (s, _) in seen.items() if s == ImpactSign.NEGATIVE]
        note = (
            f"方向矛盾真实存在（利好层: {pos_layers}；利空层: {neg_layers}）——"
            "这是合法数据：禁止综合为单一方向，报告必须分时间层分别表述"
        )

    layers = {
        h.value: {"sign": s.value, "basis": basis, "driver": HORIZON_DRIVERS[h]}
        for h, (s, basis) in seen.items()
    }

    return SkillResult(
        result={
            "layers": layers,
            "has_contradiction": has_contradiction,
            "contradiction_note": note,
        },
        formula="每时间层独立判方向（主导机制各异），矛盾保留不抹平",
        assumptions=tuple(
            f"{h.value}: {HORIZON_DRIVERS[h]}" for h in seen
        ),
        evidence_ids=merge_evidence_ids(evidence_ids),
        confidence=Confidence.MID,
        insufficient=tuple(f"{m} 层未评估" for m in missing),
    )

"""L6/factcheck.py — 数字与原文核对（模块1 领走，选题5方法论）— 接口存根

职责：把报告中引用的数字回到语料原文（quote + locator）逐个核对，
防止"数字漂移"（引用 38.2% 写成 38% 都算漂移）。

三条铁律（与 L2 存根同款）：
1. 每条核对结论带 source + source_level；
2. 核对不了的返回未核对原因，禁止默认通过；
3. 命中差异必须报差异值（原文值 vs 引用值），不做模糊"基本一致"。
"""
from __future__ import annotations

from dataclasses import dataclass

__all__ = ["Mismatch", "FactCheckResult", "factcheck_report"]


@dataclass(frozen=True)
class Mismatch:
    """一处数字漂移：引用值 vs 原文值。"""

    claim_id: str            # 引用所在的 Claim
    quoted_value: str        # 报告中的表述
    source_value: str        # 原文（quote）中的表述
    locator: str             # 原文位置（file#page）
    severity: str            # "drift"（数值漂移）/ "missing"（无原文可核）


@dataclass(frozen=True)
class FactCheckResult:
    n_checked: int
    n_match: int
    mismatches: tuple[Mismatch, ...] = ()

    @property
    def ok(self) -> bool:
        return not any(m.severity == "drift" for m in self.mismatches)


def factcheck_report(report, evidences) -> FactCheckResult:
    """逐条核对报告中 Claim 文本里的数字与 Evidence.quote 原文。

    实现注意（模块1）：
    - 数字抽取：中文语境千分位/百分号/亿元单位归一后比对；
    - 一致判据：数值相等（容差 0）——"38.2% vs 38%"是漂移不是四舍五入
      （报告数字一律照抄 Skill 输出，Skill 数字照抄证据，不存在合理舍入）；
    - 无 quote 的 C 级证据 → severity="missing"，进缺口清单不判 FAIL。
    """
    raise NotImplementedError("factcheck_report 由模块1 实现（选题5方法论）；当前为存根")

"""L2/quant_lib.py — 数值计算原语（L2 数据层 · 你写两 Tool 之一）

《架构详解与提升版.md》§3.4 的定位：quant_lib 会算回归，但**不知道该不该
用回归、结果可不可信**——那是 L3 Skill 的判断。本文件因此只有纯函数：
同样的输入必得同样的输出，无 I/O、无随机、无 LLM、无业务语义。

模块纪律：
- 只 import 标准库（math/statistics）——不依赖 numpy/scipy（等 StatsL4；
  决赛阶段若切 numpy，接口不变，只换实现）；
- 所有"该不该用、可信不可信"的判断留给 Skill：
  * Chow 检验返回 p 值与统计量，"断点该不该信"是 Skill 的裁决；
  * sensitivity 返回完整网格，"哪些格点是关键敏感因子"是 Skill 的解读；
  * 最小二乘一律返回诊断（R²、F、系数 p 值），不自作主张砍变量。

区间约定（全模块统一）：
- 区间 = (low, high) 二元组，low ≤ high（构造即校验，倒置抛错）；
- 区间乘正数 = 端点同缩放；区间乘负数 = 端点交叉翻转（如 [-1,1]×-2 →
  [-2,2]），与符号约定乙（幅度带符号）天然兼容；
- 敏感性/情景结果一律区间：点值视为 low=high 的退化区间。

Chow 检验 p 值用不完全 Beta 函数的连分数近似（正态分布特例），
无 scipy 依赖下精度 ~1e-7，够分档判断用。
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from typing import Iterable, Sequence

__all__ = [
    "interval",
    "interval_add",
    "interval_sub",
    "interval_scale",
    "interval_mul",
    "interval_contains",
    "sensitivity_oat",
    "scenario_compose",
    "ols",
    "chow_test",
]


# ======================================================================
# 1. 区间算术
# ======================================================================

def _ensure_pair(x: tuple[float, float]) -> tuple[float, float]:
    low, high = float(x[0]), float(x[1])
    if math.isnan(low) or math.isnan(high) or math.isinf(low) or math.isinf(high):
        raise ValueError(f"区间含 NaN/Inf: {x!r}")
    if low > high:
        raise ValueError(f"区间倒置 low>high: {x!r}")
    return (low, high)


def interval(low: float, high: float) -> tuple[float, float]:
    """构造区间（校验 low≤high、拒绝 NaN/Inf）。"""
    return _ensure_pair((low, high))


def interval_add(a: tuple[float, float], b: tuple[float, float]) -> tuple[float, float]:
    """区间加： (a+b) 的取值范围。"""
    a, b = _ensure_pair(a), _ensure_pair(b)
    return (a[0] + b[0], a[1] + b[1])


def interval_sub(a: tuple[float, float], b: tuple[float, float]) -> tuple[float, float]:
    """区间减： (a-b) 的取值范围。"""
    a, b = _ensure_pair(a), _ensure_pair(b)
    return (a[0] - b[1], a[1] - b[0])


def interval_scale(a: tuple[float, float], k: float) -> tuple[float, float]:
    """区间乘标量：k<0 时端点交叉。"""
    a = _ensure_pair(a)
    if math.isnan(k) or math.isinf(k):
        raise ValueError(f"标量含 NaN/Inf: {k!r}")
    lo, hi = a[0] * k, a[1] * k
    return (lo, hi) if lo <= hi else (hi, lo)


def interval_mul(a: tuple[float, float], b: tuple[float, float]) -> tuple[float, float]:
    """区间乘（端点组合，标准区间乘法）。注意：这是取值范围的保守包络，
    不是误差传播；对参与测算的具体分布不做任何假设。"""
    a, b = _ensure_pair(a), _ensure_pair(b)
    cands = (a[0] * b[0], a[0] * b[1], a[1] * b[0], a[1] * b[1])
    return (min(cands), max(cands))


def interval_contains(a: tuple[float, float], x: float) -> bool:
    a = _ensure_pair(a)
    return a[0] <= x <= a[1]


# ======================================================================
# 2. 敏感性分析（OAT：一次一因子）
# ======================================================================

@dataclass(frozen=True)
class SensitivityRow:
    factor: str
    base: float
    low: float          # 因子取低值时的函数值
    high: float         # 因子取高值时的函数值
    delta_low: float    # f(low) - f(base) —— 带符号
    delta_high: float   # f(high) - f(base) —— 带符号
    swing: float        # |delta_high - delta_low|：单因子摇摆幅度


def sensitivity_oat(
    func: "callable",
    base_point: dict[str, float],
    factor_ranges: dict[str, tuple[float, float]],
) -> list[SensitivityRow]:
    """OAT 敏感性网格：每个因子在给定区间内取端点，其余固定基准。

    func: 接受与 base_point 同键的 dict，返回 float。
    factor_ranges: {因子名: (低, 高)}。区间退化（low==high）时该因子跳过。

    返回按 swing 降序的行列表——但"哪个因子算关键"的判档在 Skill
    （读 L1/config 阈值），本函数不贴标签。
    """
    if not base_point:
        raise ValueError("base_point 不能为空")
    for name, rng in factor_ranges.items():
        if name not in base_point:
            raise ValueError(f"因子 {name} 不在 base_point 中")
        _ensure_pair(rng)

    base_value = float(func(dict(base_point)))
    if math.isnan(base_value) or math.isinf(base_value):
        raise ValueError("基准点函数值非有限")

    rows: list[SensitivityRow] = []
    for name, (lo, hi) in factor_ranges.items():
        if lo == hi:
            continue
        low_pt = dict(base_point)
        low_pt[name] = lo
        high_pt = dict(base_point)
        high_pt[name] = hi
        f_low = float(func(low_pt))
        f_high = float(func(high_pt))
        for v in (f_low, f_high):
            if math.isnan(v) or math.isinf(v):
                raise ValueError(f"因子 {name} 端点函数值非有限")
        rows.append(
            SensitivityRow(
                factor=name,
                base=base_point[name],
                low=f_low,
                high=f_high,
                delta_low=f_low - base_value,
                delta_high=f_high - base_value,
                swing=abs(f_high - f_low),
            )
        )
    rows.sort(key=lambda r: r.swing, reverse=True)
    return rows


# ======================================================================
# 3. 情景组合
# ======================================================================

def scenario_compose(
    scenarios: dict[str, tuple[float, float]],
    weights: dict[str, float],
    label_prefix: str = "scenario",
) -> dict[str, object]:
    """情景加权组合：结果仍是区间（保守包络，不是概率区间）。

    scenarios: {情景名: (low, high)}
    weights:   {情景名: 权重}——必须与 scenarios 键集完全一致、权重非负、
               和不必为 1（会归一化并在输出中带 raw_sum 披露）。

    返回 {"combined": (low, high), "weights_used": {...}, "weight_raw_sum": s}——
    "权重是否合理、主观性披露"是 Skill/S7 的事（config 里 disclosure_required），
    本函数只保证算术正确与输入纪律（键集不匹配抛错）。
    """
    if set(scenarios) != set(weights):
        raise ValueError(
            f"情景键集与权重键集不一致: scenarios={sorted(scenarios)} vs weights={sorted(weights)}"
        )
    if not scenarios:
        raise ValueError("scenarios 不能为空")
    checked: dict[str, tuple[float, float]] = {}
    for name, rng in scenarios.items():
        checked[name] = _ensure_pair(rng)
    for name, w in weights.items():
        if w < 0:
            raise ValueError(f"权重不能为负: {name}={w!r}")
    raw_sum = sum(weights.values())
    if raw_sum <= 0:
        raise ValueError(f"权重和必须为正: {raw_sum!r}")
    normalized = {k: v / raw_sum for k, v in weights.items()}

    # 区间加权包络：对每个情景，取其区间与权重乘积的区间端点组合
    lo = sum(normalized[k] * checked[k][0] for k in checked)
    hi = sum(normalized[k] * checked[k][1] for k in checked)
    if lo > hi:
        lo, hi = hi, lo
    return {
        "combined": (lo, hi),
        "weights_used": normalized,
        "weight_raw_sum": raw_sum,
    }


# ======================================================================
# 4. 最小二乘回归（纯标准库）
# ======================================================================

@dataclass(frozen=True)
class OLSResult:
    n: int
    k: int                      # 含截距的参数数
    beta: tuple[float, ...]     # 截距 + 斜率（k 个）
    r_squared: float
    adj_r_squared: float
    f_stat: float
    f_pvalue: float
    t_pvalues: tuple[float, ...]  # 与 beta 同长
    resid_ss: float             # 残差平方和


def ols(x: Sequence[Sequence[float]], y: Sequence[float]) -> OLSResult:
    """多元 OLS（含截距）。x 为 n×p（自变量，不含常数列），y 为 n。

    纯 statistics/math 实现：正规方程 + 2×2 到 k×k 的列主元高斯消元。
    p=0（纯均值）或秩亏时抛错——拟合失败要炸得响，不能静默给烂结果。
    "回归该不该用、变量怎么选"全是 Skill 的判断，这里只给诊断量。
    """
    n = len(y)
    if n == 0:
        raise ValueError("y 为空")
    if len(x) != n:
        raise ValueError(f"x 行数({len(x)}) 与 y 长度({n})不一致")
    p = len(x[0]) if n > 0 else 0
    for row in x:
        if len(row) != p:
            raise ValueError("x 行长度不一致")
    k = p + 1
    if n <= k:
        raise ValueError(f"样本不足: n={n} ≤ k={k}（含截距）")

    # 设计矩阵 X = [1, x]；正规方程 (X'X)β = X'y
    X = [[1.0] + [float(v) for v in row] for row in x]
    yv = [float(v) for v in y]

    xtx = [[sum(X[i][a] * X[i][b] for i in range(n)) for b in range(k)] for a in range(k)]
    xty = [sum(X[i][a] * yv[i] for i in range(n)) for a in range(k)]

    beta = _solve_linear(xtx, xty)

    y_mean = statistics.fmean(yv)
    tss = sum((v - y_mean) ** 2 for v in yv)
    resid = [yv[i] - sum(X[i][a] * beta[a] for a in range(k)) for i in range(n)]
    rss = sum(r * r for r in resid)
    df_resid = n - k
    r2 = 1.0 - rss / tss if tss > 0 else 1.0
    adj_r2 = 1.0 - (1.0 - r2) * (n - 1) / df_resid if df_resid > 0 else r2
    if p == 0:
        f_stat, f_p = float("nan"), float("nan")
    else:
        f_stat = ((tss - rss) / p) / (rss / df_resid) if rss > 0 and df_resid > 0 else float("nan")
        f_p = _f_sf(f_stat, p, df_resid) if not math.isnan(f_stat) else float("nan")

    # 系数 t 检验：se(β_j) = sqrt(σ² [(X'X)^-1]_jj)
    xtx_inv = _invert_symmetric(xtx)
    sigma2 = rss / df_resid
    t_pvalues = []
    for j in range(k):
        se = math.sqrt(sigma2 * xtx_inv[j][j]) if sigma2 >= 0 else float("nan")
        if se == 0 or math.isnan(se):
            t_pvalues.append(float("nan"))
            continue
        t_stat = beta[j] / se
        t_pvalues.append(_t_sf_two_sided(t_stat, df_resid))

    return OLSResult(
        n=n, k=k, beta=tuple(beta), r_squared=r2, adj_r_squared=adj_r2,
        f_stat=f_stat, f_pvalue=f_p, t_pvalues=tuple(t_pvalues), resid_ss=rss,
    )


def _solve_linear(A: list[list[float]], b: list[float]) -> list[float]:
    """列主元高斯消元（k×k，k 通常 ≤ 3）。奇异抛错。"""
    k = len(b)
    M = [row[:] + [b[i]] for i, row in enumerate(A)]
    for col in range(k):
        piv = max(range(col, k), key=lambda r: abs(M[r][col]))
        if abs(M[piv][col]) < 1e-12:
            raise ValueError("正规方程奇异（设计矩阵秩亏）——变量共线或样本不足")
        M[col], M[piv] = M[piv], M[col]
        for r in range(k):
            if r != col and M[r][col] != 0:
                factor = M[r][col] / M[col][col]
                for c in range(col, k + 1):
                    M[r][c] -= factor * M[col][c]
    return [M[i][k] / M[i][i] for i in range(k)]


def _invert_symmetric(A: list[list[float]]) -> list[list[float]]:
    """对称矩阵求逆（高斯-约当，右端挂单位阵）。奇异抛错。"""
    k = len(A)
    M = [row[:] + [1.0 if i == j else 0.0 for j in range(k)] for i, row in enumerate(A)]
    for col in range(k):
        piv = max(range(col, k), key=lambda r: abs(M[r][col]))
        if abs(M[piv][col]) < 1e-12:
            raise ValueError("矩阵奇异，无法求逆")
        M[col], M[piv] = M[piv], M[col]
        div = M[col][col]
        M[col] = [v / div for v in M[col]]
        for r in range(k):
            if r != col and M[r][col] != 0:
                factor = M[r][col]
                for c in range(2 * k):
                    M[r][c] -= factor * M[col][c]
    return [row[k:] for row in M]


# ======================================================================
# 5. F / t 分布的尾概率（不完全 Beta 连分数，无 scipy 依赖）
# ======================================================================

def _betacf(a: float, b: float, x: float) -> float:
    """不完全 Beta 的连分数部分（Lentz 算法，Numerical Recipes §6.4 原版）。"""
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < tiny:
        d = tiny
    d = 1.0 / d
    h = d
    for m in range(1, 300):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < tiny:
            d = tiny
        c = 1.0 + aa / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (a + m2 + 1.0))
        d = 1.0 + aa * d
        if abs(d) < tiny:
            d = tiny
        c = 1.0 + aa / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-12:
            break
    return h


def _beta_cont_frac(x: float, a: float, b: float) -> float:
    """正则化不完全 Beta I_x(a, b)——对称分支保证数值稳定（NR betai）。"""
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    ln_front = (
        math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
        + a * math.log(x) + b * math.log1p(-x)
    )
    front = math.exp(ln_front)
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _betacf(a, b, x) / a
    return 1.0 - front * _betacf(b, a, 1.0 - x) / b


def _f_sf(f: float, d1: int, d2: int) -> float:
    """F 分布右尾概率 P(F ≥ f)。f≤0 → 1.0。"""
    if f <= 0:
        return 1.0
    x = d2 / (d2 + d1 * f)
    return _beta_cont_frac(x, d2 / 2.0, d1 / 2.0)


def _t_sf_two_sided(t: float, df: int) -> float:
    """t 分布双尾 p 值 P(|T| ≥ |t|)。"""
    x = df / (df + t * t)
    return _beta_cont_frac(x, df / 2.0, 0.5)


# ======================================================================
# 6. Chow 断点检验
# ======================================================================

@dataclass(frozen=True)
class ChowResult:
    break_index: int           # 断点位置：样本 [0, break) vs [break, n)
    chow_stat: float
    f_pvalue: float
    rss_pooled: float
    rss_1: float
    rss_2: float
    n1: int
    n2: int
    k: int                     # 含截距参数数


def chow_test(
    x: Sequence[Sequence[float]],
    y: Sequence[float],
    break_index: int,
) -> ChowResult:
    """Chow 断点检验：样本一分为二，检验结构稳定性。

    统计量: F = [(RSS_p - RSS1 - RSS2) / k] / [(RSS1 + RSS2) / (n - 2k)]
    要求 n1 > k 且 n2 > k（两段各自可估），否则抛错。

    "断点该不该采信、对应什么政策事件"是 Skill 的裁决（架构文档：
    区分补贴退坡的结构性断点）；本函数只返回统计量与 p 值。
    """
    n = len(y)
    k = len(x[0]) + 1 if n > 0 else 1
    if not (1 <= break_index < n):
        raise ValueError(f"break_index 必须在 1..{n - 1}，收到 {break_index}")
    n1, n2 = break_index, n - break_index
    if n1 <= k or n2 <= k:
        raise ValueError(
            f"分段样本不足: n1={n1}, n2={n2}（均须 > k={k}，含截距）"
        )

    r_p = ols(x, y).resid_ss
    r_1 = ols(x[:break_index], y[:break_index]).resid_ss
    r_2 = ols(x[break_index:], y[break_index:]).resid_ss

    f_stat = ((r_p - r_1 - r_2) / k) / ((r_1 + r_2) / (n - 2 * k))
    p = _f_sf(f_stat, k, n - 2 * k)
    return ChowResult(
        break_index=break_index,
        chow_stat=f_stat,
        f_pvalue=p,
        rss_pooled=r_p,
        rss_1=r_1,
        rss_2=r_2,
        n1=n1,
        n2=n2,
        k=k,
    )

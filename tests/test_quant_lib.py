# -*- coding: utf-8 -*-
"""tests/test_quant_lib.py — L2/quant_lib 数值计算原语测试

关键数值断言：
  - 区间算术端点行为（含负缩放翻转、区间乘包络）；
  - OLS 在已知生成过程 y = 3 + 2x 上恢复系数（±1e-6）；
  - OLS t/F p 值与教科书 F(1,10)@0.95=4.96、t 双尾对齐；
  - Chow 检验：同结构数据 p 大、断点数据 p 极小、统计量与手算一致；
  - F 分布右尾的分位数反查（F_sf(q)≈0.05 → q≈临界值）。

运行：venv\\Scripts\\python tests\\test_quant_lib.py（exit 0 = 全过）
"""
import math
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "项目"))

from L2 import quant_lib as ql  # noqa: E402

results = []


def chk(name, fn):
    try:
        fn()
        results.append(("PASS", name))
    except Exception as e:
        results.append(("FAIL", f"{name}: {type(e).__name__}: {str(e)[:160]}"))


def t_interval_basic():
    assert ql.interval(1.0, 2.0) == (1.0, 2.0)
    assert ql.interval_add((1, 2), (10, 20)) == (11, 22)
    assert ql.interval_sub((1, 2), (10, 20)) == (-19, -8)
    assert ql.interval_scale((1, 2), 3) == (3, 6)
    assert ql.interval_scale((1, 2), -3) == (-6, -3)   # 负缩放翻转
    assert ql.interval_mul((-1, 1), (2, 3)) == (-3, 3)  # 端点组合包络
    assert ql.interval_contains((0, 1), 0.5)
    assert not ql.interval_contains((0, 1), 1.5)
    for bad in ((2, 1), (float("nan"), 1), (float("inf"), 2)):
        try:
            ql.interval(*bad)
            raise AssertionError(f"非法区间 {bad} 没被拦住")
        except ValueError:
            pass


def t_sensitivity():
    # f(x, y) = x * y，基准 (2, 3)，x∈[1,4]，y∈[2,5]
    rows = ql.sensitivity_oat(
        lambda p: p["x"] * p["y"],
        {"x": 2.0, "y": 3.0},
        {"x": (1.0, 4.0), "y": (2.0, 5.0)},
    )
    by = {r.factor: r for r in rows}
    # OAT：动一个因子时其余固定在基准。x: f(1,3)=3→f(4,3)=12，swing=9；
    # y: f(2,2)=4→f(2,5)=10，swing=6（x 更敏感，应排第一）
    assert abs(by["x"].swing - 9.0) < 1e-9
    assert abs(by["y"].swing - 6.0) < 1e-9
    assert abs(by["x"].base - 2.0) < 1e-9
    assert abs(by["x"].delta_high - 6.0) < 1e-9  # 12 - 6
    # 行按 swing 降序
    sw = [r.swing for r in rows]
    assert sw == sorted(sw, reverse=True)
    # 退化区间跳过
    rows2 = ql.sensitivity_oat(
        lambda p: p["x"], {"x": 1.0}, {"x": (1.0, 1.0)}
    )
    assert rows2 == []


def t_scenario():
    out = ql.scenario_compose(
        {"opt": (10, 12), "neu": (5, 6), "pes": (1, 2)},
        {"opt": 0.25, "neu": 0.5, "pes": 0.25},
    )
    lo = 0.25 * 10 + 0.5 * 5 + 0.25 * 1
    hi = 0.25 * 12 + 0.5 * 6 + 0.25 * 2
    assert out["combined"] == (lo, hi)
    assert abs(out["weight_raw_sum"] - 1.0) < 1e-12
    # 权重未归一：自动归一并披露 raw_sum
    out2 = ql.scenario_compose(
        {"a": (0, 1)}, {"a": 2.0}
    )
    assert out2["combined"] == (0.0, 1.0)
    assert out2["weight_raw_sum"] == 2.0
    # 键集不一致抛错
    try:
        ql.scenario_compose({"a": (0, 1)}, {"b": 1.0})
        raise AssertionError("键集不一致没拦住")
    except ValueError:
        pass
    # 负权重抛错
    try:
        ql.scenario_compose({"a": (0, 1)}, {"a": -1.0})
        raise AssertionError("负权重没拦住")
    except ValueError:
        pass


def t_ols_recovery():
    # y = 3 + 2x + 无噪声 → 精确恢复
    xs = [float(i) for i in range(1, 13)]
    x = [[v] for v in xs]
    y = [3.0 + 2.0 * v for v in xs]
    r = ql.ols(x, y)
    assert abs(r.beta[0] - 3.0) < 1e-6 and abs(r.beta[1] - 2.0) < 1e-6
    assert r.r_squared > 1 - 1e-12
    assert r.resid_ss < 1e-12


def t_ols_pvalues():
    # F(1, 10) 95% 临界值 ≈ 4.9646
    q = 4.9646
    p = ql._f_sf(q, 1, 10)
    assert abs(p - 0.05) < 5e-4, f"F_sf(4.9646,1,10)={p}"
    # t(10) 双尾：t=2.228 → p≈0.05
    p2 = ql._t_sf_two_sided(2.228, 10)
    assert abs(p2 - 0.05) < 5e-4, f"t 双尾(2.228,10)={p2}"
    # 加噪回归：斜率 t 值应显著（p < 0.01）
    x = [[float(i)] for i in range(20)]
    y = [1.0 + 0.5 * i + ((i * 37) % 11 - 5) * 0.05 for i in range(20)]
    r = ql.ols(x, y)
    assert r.t_pvalues[1] < 0.01
    assert 0.9 < r.r_squared < 1.0


def t_chow_stable():
    # 同结构两段 + 与 x 正交的确定性扰动 → p 不小（不能拒绝稳定性）
    # （噪声取 ((i*13)%7-3)*0.1 的锯齿模式，且样本均值≈0，与 x 近似正交）
    x = [[float(i)] for i in range(24)]
    noise = [((i * 13) % 7 - 3) * 0.1 for i in range(24)]
    # 去均值，严格与常数列正交，避免残差结构效应
    noise = [v - sum(noise) / len(noise) for v in noise]
    y = [2.0 + 1.5 * i + noise[i] for i in range(24)]
    r = ql.chow_test(x, y, break_index=12)
    assert r.f_pvalue > 0.05, f"同结构数据 Chow p={r.f_pvalue}"


def t_chow_break():
    # 前段斜率 1.0，后段斜率 3.0 → 显著断点
    x = [[float(i)] for i in range(24)]
    y = [1.0 + 1.0 * i + ((i * 11) % 5 - 2) * 0.05 for i in range(12)] + \
        [1.0 + 3.0 * i + ((i * 11) % 5 - 2) * 0.05 for i in range(12, 24)]
    r = ql.chow_test(x, y, break_index=12)
    assert r.f_pvalue < 1e-4, f"断点数据 Chow p={r.f_pvalue}"
    # 统计量与定义式手算一致性
    f_manual = ((r.rss_pooled - r.rss_1 - r.rss_2) / r.k) / (
        (r.rss_1 + r.rss_2) / (r.n1 + r.n2 - 2 * r.k))
    assert abs(r.chow_stat - f_manual) < 1e-9
    # 样本不足抛错
    try:
        ql.chow_test(x[:4], y[:4], break_index=2)
        raise AssertionError("样本不足没拦住")
    except ValueError:
        pass


chk("区间算术端点行为", t_interval_basic)
chk("OAT 敏感性（swing/退化跳过）", t_sensitivity)
chk("情景组合（归一/键集/负权重）", t_scenario)
chk("OLS 精确恢复系数", t_ols_recovery)
chk("OLS t/F p 值数值对齐", t_ols_pvalues)
chk("Chow：同结构 p>0.05", t_chow_stable)
chk("Chow：断点 p<1e-4 且与手算一致", t_chow_break)

fails = [n for s, n in results if s == "FAIL"]
for s, n in results:
    print(s, n)
print(f"TOTAL: {len(results)}  FAIL: {len(fails)}")
sys.exit(1 if fails else 0)

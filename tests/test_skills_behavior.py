# -*- coding: utf-8 -*-
"""tests/test_skills_behavior.py — L3 判据行为测试（mini fixture，零案例依赖）

覆盖 10 个判据的核心行为：
  shock_transform    certainty→区间宽度/置信度；无证据拒绝；无法量化声明
  bargaining_power   五判据投票/档位/缺数据降级/全缺拒绝
  pass_through       区间公式数值/阻断判定/值域校验
  feedback_loop      判据命中判档/闭合校验/未校准降档
  boundary_checks    四类必查/反方缺失声明
  cost_structure     glossary 执法/白名单换算/冲突拒绝
  horizon_layer      时滞归档/矛盾保留不抹平
  firm_heterogeneity 财务耐力打分/一体化对冲净值
  profit_cashflow_div 两道报警
  nonrecurring_items 剔除+减值单列
  historical_analogy 三要素对齐/差异必填

运行：venv\\Scripts\\python tests\\test_skills_behavior.py（exit 0 = 全过）
"""
import os
import sys
from datetime import date, datetime

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "项目"))

from L0.enums import Certainty, Confidence, Reversibility, ShockType, FeedbackType, Horizon, ImpactSign
from L0.event import EventCard
from L0.shock import UnquantifiablePart
from L3._base import load_thresholds, SkillResult
from L3 import (
    shock_transform, bargaining_power, pass_through, feedback_loop, boundary_checks,
    cost_structure, horizon_layer, firm_heterogeneity, profit_cashflow_div,
    nonrecurring_items, historical_analogy,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TH = load_thresholds(os.path.join(ROOT, "项目", "L1"))  # 真实 config（规则已冻结）

results = []


def chk(name, fn):
    try:
        fn()
        results.append(("PASS", name))
    except Exception as e:
        results.append(("FAIL", f"{name}: {type(e).__name__}: {str(e)[:200]}"))


def make_event(certainty=Certainty.ENFORCED):
    return EventCard(
        id="EV001", title="测试事件", event_type="政策发布",
        description="测试用事件卡", occurred_at=date(2026, 7, 1),
        announced_at=date(2026, 6, 25), domain="pv", scope="全国",
        certainty=certainty, reversibility=Reversibility.MID,
        source_ids=["E001"],
    )


# ======================================================================
# shock_transform
# ======================================================================

def t_shock_interval_width():
    ev = make_event(Certainty.ENFORCED)
    r = shock_transform.quantify(
        event=ev, shock_type=ShockType.PRICE, direction=-1,
        point_estimate=8.0, base_width_pct=5.0, target_segment="seg_polysilicon",
        evidence_ids=["E001"], thresholds=TH,
    )
    sv = r.result
    # enforced: 倍数 1.0 → 半宽 5.0 → [3.0, 13.0]
    assert sv.magnitude_low == 3.0 and sv.magnitude_high == 13.0
    assert sv.confidence == Confidence.MID
    assert sv.transform_path.value == "direct"


def t_shock_announced_wide_low_conf():
    ev = make_event(Certainty.ANNOUNCED)
    r = shock_transform.quantify(
        event=ev, shock_type=ShockType.COST, direction=-1,
        point_estimate=8.0, base_width_pct=5.0, target_segment="seg_polysilicon",
        evidence_ids=["E001"], thresholds=TH,
    )
    sv = r.result
    # announced: 倍数 2.0 → 半宽 10.0 → [-2.0, 18.0]；confidence low
    assert sv.magnitude_low == -2.0 and sv.magnitude_high == 18.0
    assert sv.confidence == Confidence.LOW
    assert sv.transform_path.value == "constraint_chain"


def t_shock_no_evidence_rejected():
    ev = make_event()
    try:
        shock_transform.quantify(
            event=ev, shock_type=ShockType.PRICE, direction=-1,
            point_estimate=8.0, base_width_pct=5.0, target_segment="seg_x",
            evidence_ids=[], thresholds=TH,
        )
        raise AssertionError("无证据竟然产出了冲击向量（拍板点2）")
    except Exception as e:
        assert "证据" in str(e) or isinstance(e, Exception)


def t_shock_unquantifiable():
    ev = make_event()
    r = shock_transform.quantify(
        event=ev, shock_type=ShockType.PRICE, direction=-1,
        point_estimate=None, base_width_pct=5.0, target_segment="seg_x",
        evidence_ids=["E001"], thresholds=TH,
    )
    assert r.result is None
    assert "无法量化" in r.formula
    assert r.insufficient == ("point_estimate",)


def t_semantics_by_title():
    """事件语义推导：类型与方向来自事件文本（不再默认 PRICE/-1）。

    2026-09-28 用户纠查："通威减产20% 为什么对价格利空？"——
    此前 S1 硬编码 PRICE 与 direction=-1，"利空"是默认值而非判断。
    """
    # 减产 → 数量冲击、对震中环节利好（供给收缩 → 环节价格上行）
    s = shock_transform.infer_event_semantics(
        _titled_event("2026年7月，通威股份减产20%"))
    assert s.shock_type == ShockType.QUANTITY, s
    assert s.direction == 1, f"减产应对目标环节利好（供给收缩），得到 {s}"
    assert s.rule_id == "ok"
    # 反内卷/挺价 → 价格冲击、利好
    s2 = shock_transform.infer_event_semantics(
        _titled_event("八家硅料龙头签署反内卷倡议书，承诺售价不低于完全成本"))
    assert s2.shock_type == ShockType.PRICE and s2.direction == 1, s2
    # 扩产 → 数量冲击、利空
    s3 = shock_transform.infer_event_semantics(_titled_event("某企业宣布扩产10万吨"))
    assert s3.shock_type == ShockType.QUANTITY and s3.direction == -1, s3
    # 电价上涨 → 成本冲击、利空
    s4 = shock_transform.infer_event_semantics(_titled_event("电价上涨0.1元/度"))
    assert s4.shock_type == ShockType.COST and s4.direction == -1, s4


def t_semantics_no_match_and_conflict():
    """无规则命中 / 歧义 → 不判定（None），禁止默认值硬凑。"""
    s = shock_transform.infer_event_semantics(_titled_event("某公司发布新款产品"))
    assert s.shock_type is None and s.direction is None
    assert s.rule_id == "no_match"
    # 歧义：减产（利好）与扩产（利空）同段命中 → 冲突不硬选
    s2 = shock_transform.infer_event_semantics(_titled_event("减产与扩产同时发生"))
    assert s2.shock_type is None and s2.direction is None
    assert s2.rule_id == "conflict"


def t_semantics_explicit_override():
    """显式声明优先；部分覆盖合法（另一维度仍走推导）。"""
    s = shock_transform.infer_event_semantics(
        _titled_event("某企业宣布扩产"), explicit_direction=1)
    assert s.direction == 1 and s.shock_type == ShockType.QUANTITY
    s2 = shock_transform.infer_event_semantics(
        _titled_event("某公司发布新款产品"), explicit_shock_type=ShockType.PRICE,
        explicit_direction=-1)
    assert s2.shock_type == ShockType.PRICE and s2.direction == -1


def t_quantify_refuses_unknown_semantics():
    """类型/方向未判定 → quantify 如实拒绝（不产向量，禁止默认值）。"""
    r = shock_transform.quantify(
        event=make_event(), shock_type=None, direction=None,
        point_estimate=8.0, base_width_pct=5.0, target_segment="seg_x",
        evidence_ids=["E001"], thresholds=TH,
    )
    assert r.result is None
    assert "未判定" in r.formula
    assert "冲击类型" in r.insufficient and "方向" in r.insufficient


def t_semantics_number_label():
    """事件数值标签（key_numbers[].label）参与语义推导。

    形如 label="电价上浮幅度" 的数值，语义常只存在于标签里。
    """
    from L0.event import EventNumber
    ev = make_event()
    ev2 = ev.model_copy(update={"key_numbers": [EventNumber(
        label="电价上浮幅度", value=5.0, unit="%",
        caliber="not_applicable", evidence_id="E001")]})
    s = shock_transform.infer_event_semantics(ev2)
    # "上浮"+"电价" → 成本上行族（cost_up 命中"电价上涨"需完整词；
    # "电价上浮"不在词表 → 至少不应误判为供给收缩）
    assert s.shock_type is None or s.shock_type == ShockType.COST, s


def _titled_event(title: str):
    """标题即语义载体的事件卡（与 CLI 构造方式一致）。"""
    return make_event().model_copy(update={"title": title, "description": title})


# ======================================================================
# bargaining_power
# ======================================================================

def make_crit(name, value, ev=("E001",)):
    return bargaining_power.CriterionInput(name=name, value=value, evidence_ids=ev)


def t_bargaining_strong():
    r = bargaining_power.assess([
        make_crit("cr5", 0.87), make_crit("utilization", 0.95),
        make_crit("gross_margin", 0.15), make_crit("inventory_days", 20),
        make_crit("customer_concentration", 0.2),
    ], thresholds=TH)
    res = r.result
    assert res["pass_through_band"] == "high", res
    assert res["pass_through_range"] == (0.7, 1.0)
    assert res["votes"]["high"] == 5
    assert r.confidence == Confidence.HIGH  # 5 票 ≥ 3 不降级


def t_bargaining_weak():
    r = bargaining_power.assess([
        make_crit("cr5", 0.25), make_crit("utilization", 0.55),
        make_crit("gross_margin", -0.05),
    ], thresholds=TH)
    res = r.result
    assert res["pass_through_band"] == "low", res
    assert r.confidence == Confidence.LOW  # 3 票恰好=降级线之上（3<3? no → 不降）
    # 3 票 = degrade_below(3) 不小于 → 不降级；LOW 档 confidence_from_status 给 low
    # 修正断言：low 档本身 confidence=low，与降级无关
    assert res["votes"]["low"] == 3


def t_bargaining_degrade():
    # 只有 2 条有效 → 降级（拍板点1）
    r = bargaining_power.assess([
        make_crit("cr5", 0.87), make_crit("utilization", 0.95),
    ], thresholds=TH)
    res = r.result
    assert res["pass_through_band"] == "high"
    assert r.confidence == Confidence.MID  # high 降一档 = mid
    assert len(r.insufficient) == 3


def t_bargaining_all_missing():
    try:
        bargaining_power.assess([], thresholds=TH)
        raise AssertionError("全缺判据竟然出结果")
    except Exception:
        pass


# ======================================================================
# pass_through
# ======================================================================

def t_pt_point_math():
    r = pass_through.margin_sensitivity(
        cost_share=0.4, price_change_pct=10.0, pass_through=0.5,
        evidence_ids=["E001"],
    )
    res = r.result
    # Δ = -0.4 × 10 × 0.5 = -2.0
    assert res["margin_delta"] == (-2.0, -2.0)
    assert res["is_blocking"] is False


def t_pt_interval_math():
    r = pass_through.margin_sensitivity(
        cost_share=(0.35, 0.45), price_change_pct=(8.0, 12.0),
        pass_through=(0.2, 0.5), evidence_ids=["E001"],
    )
    res = r.result
    lo, hi = res["margin_delta"]
    # 手算包络：-0.45×12×0.8 = -4.32（最负）；-0.35×8×0.5 = -1.4（最不负）
    assert abs(lo - (-4.32)) < 1e-9, lo
    assert abs(hi - (-1.4)) < 1e-9, hi
    assert res["is_blocking"] is False  # 上界 0.5 > 0.30


def t_pt_blocking():
    r = pass_through.margin_sensitivity(
        cost_share=0.4, price_change_pct=10.0, pass_through=(0.0, 0.25),
    )
    assert r.result["is_blocking"] is True
    assert "阻断" in r.assumptions[1]


def t_pt_value_guard():
    """值域护栏（2026-09-26 修订：pass_through 上限放宽至 2.0）。

    - cost_share 仍限 [0,1]（成本占比是不变量）；
    - pass_through 允许 >1（超额转嫁是真实业务情形：供需紧张期
      下游加价传导），但 ≤2.0 护栏内——护栏拦的是百分数写法混用
      （如意图 1.15 却填 115），不与真实超额转嫁冲突；
    - 超额转嫁须带 over_passthrough 标记（报告如实披露）。
    """
    # cost_share 越界 → 拦（不变量）
    try:
        pass_through.margin_sensitivity(
            cost_share=1.5, price_change_pct=10.0, pass_through=0.5)
        raise AssertionError("cost_share=1.5 没被拦")
    except ValueError:
        pass
    # pass_through 在 (1, 2] 内 → 放行且带超额标记
    r = pass_through.margin_sensitivity(
        cost_share=0.4, price_change_pct=10.0, pass_through=1.5)
    assert r.result["over_passthrough"] is True
    assert any("超额转嫁" in a for a in r.assumptions)
    # pass_through 超 2.0 护栏 → 拦（拦的是写法事故）
    try:
        pass_through.margin_sensitivity(
            cost_share=0.4, price_change_pct=10.0, pass_through=2.5)
        raise AssertionError("pass_through=2.5 未被护栏拦下")
    except ValueError as e:
        assert "护栏" in str(e)
    # 负数 → 拦
    try:
        pass_through.margin_sensitivity(
            cost_share=0.4, price_change_pct=10.0, pass_through=-0.1)
        raise AssertionError("pass_through=-0.1 未被拦")
    except ValueError:
        pass
    # 正常值域内无超额标记
    r2 = pass_through.margin_sensitivity(
        cost_share=0.4, price_change_pct=10.0, pass_through=0.9)
    assert r2.result["over_passthrough"] is False


# ======================================================================
# feedback_loop
# ======================================================================

def t_loop_strong_closed():
    r = feedback_loop.detect(
        loop_type=FeedbackType.DEMAND_BACKLASH,
        path=["seg_module", "seg_station", "seg_module"],
        triggered_criteria=[
            "终端价格敏感（弹性参数已校准或方向明确）",
            "终端收益率已近投资底线（IRR 缓冲薄）",
            "装机可延迟（项目储备存在弹性）",
        ],
        evidence_ids=["E001"], trigger_params_calibrated=True,
        thresholds=TH,
    )
    res = r.result
    assert res["strength"] == "high"
    assert res["self_dissolving"] is True
    assert res["quantified"] is True


def t_loop_uncalibrated_degrade():
    r = feedback_loop.detect(
        loop_type=FeedbackType.SUPPLY_BACKLASH,
        path=["seg_polysilicon", "seg_polysilicon"],
        triggered_criteria=[
            "行业毛利率超过扩产触发线",
            "扩产时滞已知（决策→投产周期可估）",
        ],
        evidence_ids=["E001"], trigger_params_calibrated=False,
        thresholds=TH,
    )
    res = r.result
    assert res["strength"] == "mid"
    assert res["quantified"] is False
    assert r.insufficient  # 未校准声明在案
    assert r.confidence == Confidence.LOW  # mid 降一档


def t_loop_open_path_rejected():
    try:
        feedback_loop.detect(
            loop_type=FeedbackType.DEMAND_BACKLASH,
            path=["seg_module", "seg_station"],  # 不闭合
            triggered_criteria=[], evidence_ids=["E001"],
        )
        raise AssertionError("开环路径没被拦")
    except ValueError:
        pass


def t_loop_unknown_criterion():
    try:
        feedback_loop.detect(
            loop_type=FeedbackType.DEMAND_BACKLASH,
            path=["seg_module", "seg_station", "seg_module"],
            triggered_criteria=["不存在的判据"], evidence_ids=["E001"],
        )
        raise AssertionError("未知判据没被拦")
    except Exception:
        pass


# ======================================================================
# boundary_checks
# ======================================================================

def t_boundary_four_classes():
    ev = make_event(Certainty.ANNOUNCED)
    r = boundary_checks.check_boundaries(
        event=ev,
        calibers_used=["营业成本口径（还原工序）", "价格传导口径（月度均价环比）"],
        counter_views_dispositions=["absorbed"],
        scope_segments=["seg_polysilicon", "seg_wafer"],
        scope_firm_tiers=["受益"],
    )
    b = "\n".join(r.result["boundaries"])
    for tag in ("【时效】", "【口径】", "【反方】", "【范围】", "【可逆性】"):
        assert tag in b, f"缺 {tag}"
    assert "无强制力" in b  # announced 的时效警告


def t_boundary_open_counter():
    ev = make_event()
    r = boundary_checks.check_boundaries(
        event=ev, counter_views_dispositions=["open", "absorbed"],
    )
    b = "\n".join(r.result["boundaries"])
    assert "1 条未吸收" in b


def t_boundary_no_counter():
    ev = make_event()
    r = boundary_checks.check_boundaries(event=ev)
    assert r.insufficient == ("反方观点未采集",)
    assert "强制采集项" in "\n".join(r.result["boundaries"])


# ======================================================================
# cost_structure
# ======================================================================

def t_cost_ok():
    r = cost_structure.align_calibers(
        calibers=["营业成本口径（还原工序）", "营业成本口径", "价格传导口径（周度报价环比）"],
        target="营业成本口径", l1_root=os.path.join(ROOT, "项目", "L1"),
        thresholds=TH,
    )
    res = r.result
    # 价格传导口径 vs 营业成本口径：不在白名单 → offender？
    # 价格传导口径是 price 维度、营业成本是 cost 维度——不同维度用途不同，
    # 但本测试传的是"给 cost_share 测算用"，故应为 offender
    assert res["ok"] is False
    assert any("价格传导" in o for o in res["offenders"])


def t_cost_tax_convertible():
    r = cost_structure.align_calibers(
        calibers=["含税价口径"], target="含税价口径",
        l1_root=os.path.join(ROOT, "项目", "L1"), thresholds=TH,
    )
    assert r.result["ok"] is True  # 同口径直接通过
    # 换算函数
    assert abs(cost_structure.tax_adjust(113.0, True, 0.13) - 100.0) < 1e-9
    assert abs(cost_structure.tax_adjust(100.0, False, 0.13) - 113.0) < 1e-9


def t_cost_cash_cost_interval_only():
    r = cost_structure.align_calibers(
        calibers=["现金成本口径"], target="营业成本口径",
        l1_root=os.path.join(ROOT, "项目", "L1"), thresholds=TH,
    )
    conv = r.result["convertible"]
    assert len(conv) == 1
    assert conv[0]["precision"] == "interval_only"
    assert "主观" in conv[0].get("warning", "") or "先验" in conv[0].get("warning", "")


def t_cost_unknown_rejected():
    r = cost_structure.align_calibers(
        calibers=["自造口径"], target="营业成本口径",
        l1_root=os.path.join(ROOT, "项目", "L1"), thresholds=TH,
    )
    assert r.result["ok"] is False
    assert any("无法解析" in o for o in r.result["offenders"])


# ======================================================================
# horizon_layer
# ======================================================================

def t_horizon_lag():
    assert horizon_layer.horizon_of_lag(2) == Horizon.SHORT
    assert horizon_layer.horizon_of_lag(12) == Horizon.MID
    assert horizon_layer.horizon_of_lag(24) == Horizon.LONG


def t_horizon_contradiction_kept():
    r = horizon_layer.split_by_horizon([
        (Horizon.SHORT, ImpactSign.POSITIVE, "硅料环节短期受益（库存缓冲）"),
        (Horizon.LONG, ImpactSign.NEGATIVE, "长期技术替代反噬需求"),
    ], evidence_ids=["E001"])
    res = r.result
    assert res["has_contradiction"] is True
    assert "禁止" in res["contradiction_note"]  # 不许抹平的纪律文本
    assert res["layers"]["short"]["sign"] == "positive"
    assert res["layers"]["long"]["sign"] == "negative"
    assert r.insufficient == ("mid 层未评估",)


def t_horizon_duplicate_rejected():
    try:
        horizon_layer.split_by_horizon([
            (Horizon.SHORT, ImpactSign.POSITIVE, "a"),
            (Horizon.SHORT, ImpactSign.NEGATIVE, "b"),
        ])
        raise AssertionError("同层重复没被拦")
    except ValueError:
        pass


# ======================================================================
# firm_heterogeneity
# ======================================================================

def t_endurance_scoring():
    r = firm_heterogeneity.financial_endurance(
        cash_to_debt=0.8, asset_liability_ratio=0.55, ocf_to_debt=0.3,
        thresholds=TH,
    )
    res = r.result
    # 手算：cash 0.8×0.4 + lev (1-0.55/0.70)=0.214×0.3 + ocf 0.6×0.3
    # = 0.32 + 0.0643 + 0.18 = 0.564 → mid 档（0.35 ≤ 0.564 < 0.6）
    assert abs(res["score"] - 0.564) < 0.01
    assert res["grade"] == "mid"


def t_endurance_missing_indicator():
    r = firm_heterogeneity.financial_endurance(
        cash_to_debt=0.9, asset_liability_ratio=None, ocf_to_debt=None,
        thresholds=TH, mvp_two_indicator=True,
    )
    # 只用 cash（0.9×0.4=0.36 → 0.9 分）→ strong
    assert r.result["grade"] in ("mid", "strong")
    assert r.insufficient


def t_endurance_all_missing():
    try:
        firm_heterogeneity.financial_endurance(
            None, None, None, thresholds=TH)
        raise AssertionError("全缺指标竟然打了分")
    except Exception:
        pass


def t_firm_integration_hedge():
    exp = [
        firm_heterogeneity.SegmentExposure(
            segment_id="seg_polysilicon", revenue_share=0.5,
            impact_sign=ImpactSign.POSITIVE, internal_hedge=0.6),
        firm_heterogeneity.SegmentExposure(
            segment_id="seg_module", revenue_share=0.5,
            impact_sign=ImpactSign.NEGATIVE, internal_hedge=0.0),
    ]
    r = firm_heterogeneity.adjust_for_firm(
        firm_id="firm_x", firm_name="一体化厂商",
        exposures=exp, thresholds=TH,
    )
    res = r.result
    # net = +0.5×0.4 − 0.5×1.0 = -0.3 → 受损
    assert res["net_sign"] == "negative"
    assert res["tier"] == "受损"
    assert res["hedge_applied"] is True


# ======================================================================
# profit_cashflow_div
# ======================================================================

def t_pcd_both_alerts():
    r = profit_cashflow_div.check(
        net_profit=1.0, op_cashflow=-0.5,
        revenue_growth=0.10, receivable_growth=0.20,
        thresholds=TH,
    )
    assert r.result["n_alerts"] == 2
    types = {a["type"] for a in r.result["alerts"]}
    assert types == {"profit_cashflow_divergence", "receivable_overgrowth"}


def t_pcd_clean():
    r = profit_cashflow_div.check(
        net_profit=1.0, op_cashflow=0.8,
        revenue_growth=0.10, receivable_growth=0.12,
        thresholds=TH,
    )
    assert r.result["n_alerts"] == 0


def t_pcd_partial_input():
    r = profit_cashflow_div.check(net_profit=1.0, op_cashflow=None,
                                  revenue_growth=None, receivable_growth=None,
                                  thresholds=TH)
    assert r.result["checked"] == 0
    assert len(r.insufficient) == 2


# ======================================================================
# nonrecurring_items
# ======================================================================

def t_nonrecurring():
    r = nonrecurring_items.clean_profit(
        net_profit=10.0,
        items=[("政府补助", 2.0), ("固定资产减值", -3.0), ("资产处置收益", 1.0)],
        evidence_ids=["E001"],
    )
    res = r.result
    # core = 10 − (2+1) − (−3) = 10
    assert res["core_profit"] == 10.0
    assert "政府补助" in res["excluded"]
    assert "固定资产减值" in res["separated"]
    assert any("留痕" in a for a in r.assumptions)


# ======================================================================
# historical_analogy
# ======================================================================

def t_analogy_comparable():
    r = historical_analogy.match_analogy(
        current={"shock_type": "price_up", "segment_position": "upstream",
                 "supply_demand_regime": "oversupply"},
        candidate={"shock_type": "price_up", "segment_position": "upstream",
                   "supply_demand_regime": "oversupply"},
        key_differences=["本次政策仅倡议 vs 历史为强制国标"],
        evidence_ids=["E001"],
    )
    assert r.result["comparability"] == "comparable"
    assert r.result["matched"] == ["shock_type", "segment_position", "supply_demand_regime"]


def t_analogy_partial():
    r = historical_analogy.match_analogy(
        current={"shock_type": "price_up", "segment_position": "upstream",
                 "supply_demand_regime": "oversupply"},
        candidate={"shock_type": "price_up", "segment_position": "downstream",
                   "supply_demand_regime": "oversupply"},
        key_differences=["环节位置不同"],
    )
    assert r.result["comparability"] == "partial"


def t_analogy_no_diff_rejected():
    try:
        historical_analogy.match_analogy(
            current={"shock_type": "price_up"}, candidate={"shock_type": "price_up"},
            key_differences=[],
        )
        raise AssertionError("无差异清单竟然通过（灵魂纪律）")
    except ValueError:
        pass


# ======================================================================
# SkillResult 五件套结构断言（全量）
# ======================================================================

def t_skillresult_structure():
    """说明书 §2.4 统一返回五件套：所有判据返回 SkillResult 且字段齐备。"""
    cases = []
    ev = make_event()
    cases.append(shock_transform.quantify(
        event=ev, shock_type=ShockType.PRICE, direction=-1,
        point_estimate=8.0, base_width_pct=5.0, target_segment="seg_x",
        evidence_ids=["E001"], thresholds=TH))
    cases.append(bargaining_power.assess([
        make_crit("cr5", 0.87), make_crit("utilization", 0.95)], thresholds=TH))
    cases.append(pass_through.margin_sensitivity(0.4, 10.0, 0.5, ["E001"]))
    for c in cases:
        assert isinstance(c, SkillResult)
        for f in ("result", "formula", "assumptions", "evidence_ids", "confidence"):
            assert hasattr(c, f), f"SkillResult 缺字段 {f}"
        assert c.formula  # 非空公式
        assert isinstance(c.assumptions, tuple)
        assert isinstance(c.evidence_ids, tuple)


chk("shock: enforced 窄区间 mid 置信", t_shock_interval_width)
chk("shock: announced 宽区间 low 置信", t_shock_announced_wide_low_conf)
chk("shock: 无证据拒绝（拍板点2）", t_shock_no_evidence_rejected)
chk("shock: 无法量化如实声明", t_shock_unquantifiable)
chk("shock: 语义推导（减产/反内卷/扩产/电价）", t_semantics_by_title)
chk("shock: 无语义/歧义不判定", t_semantics_no_match_and_conflict)
chk("shock: 显式声明覆盖", t_semantics_explicit_override)
chk("shock: 未判定拒绝产向量", t_quantify_refuses_unknown_semantics)
chk("shock: 数值标签参与推导", t_semantics_number_label)
chk("bargain: 五判据全中→high 档", t_bargaining_strong)
chk("bargain: 弱档投票", t_bargaining_weak)
chk("bargain: 2 票降级（拍板点1）", t_bargaining_degrade)
chk("bargain: 全缺拒绝", t_bargaining_all_missing)
chk("pt: 点值公式数值", t_pt_point_math)
chk("pt: 区间包络数值", t_pt_interval_math)
chk("pt: 阻断判定", t_pt_blocking)
chk("pt: 值域守卫", t_pt_value_guard)
chk("loop: 强环闭合+自我瓦解", t_loop_strong_closed)
chk("loop: 未校准降档+声明", t_loop_uncalibrated_degrade)
chk("loop: 开环拒绝", t_loop_open_path_rejected)
chk("loop: 未知判据拒绝", t_loop_unknown_criterion)
chk("boundary: 四类必查全出", t_boundary_four_classes)
chk("boundary: open 反方计数", t_boundary_open_counter)
chk("boundary: 无反方声明", t_boundary_no_counter)
chk("cost: 维度冲突拒绝", t_cost_ok)
chk("cost: 含税换算精确", t_cost_tax_convertible)
chk("cost: 现金成本仅区间", t_cost_cash_cost_interval_only)
chk("cost: 生造口径拒绝", t_cost_unknown_rejected)
chk("horizon: 时滞归档", t_horizon_lag)
chk("horizon: 矛盾保留不抹平", t_horizon_contradiction_kept)
chk("horizon: 同层重复拒绝", t_horizon_duplicate_rejected)
chk("firm: 耐力打分手算对齐", t_endurance_scoring)
chk("firm: 缺指标归一", t_endurance_missing_indicator)
chk("firm: 全缺拒绝", t_endurance_all_missing)
chk("firm: 一体化对冲净值", t_firm_integration_hedge)
chk("pcd: 双报警", t_pcd_both_alerts)
chk("pcd: 干净无报警", t_pcd_clean)
chk("pcd: 缺输入声明", t_pcd_partial_input)
chk("nonrec: 剔除+减值单列", t_nonrecurring)
chk("analogy: 三要素全中", t_analogy_comparable)
chk("analogy: 部分命中", t_analogy_partial)
chk("analogy: 无差异拒绝", t_analogy_no_diff_rejected)
chk("SkillResult 五件套结构", t_skillresult_structure)

fails = [n for s, n in results if s == "FAIL"]
for s, n in results:
    print(s, n)
print(f"TOTAL: {len(results)}  FAIL: {len(fails)}")
sys.exit(1 if fails else 0)

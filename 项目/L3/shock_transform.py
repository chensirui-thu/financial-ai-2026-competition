"""L3/shock_transform.py — 冲击量化判据（MVP 三必保之一）

《架构详解与提升版.md》缺陷②的解法：政策/事件 → 可测算冲击向量。
三条转换路径：
    价格冲击 → 直接取价格变动幅度（价格序列，A级）
    数量冲击 → 供给/需求变动量（产能退出、配额、装机）
    成本冲击 → 单位成本变动（能耗标准→电费、退税取消→税负）

政策类走"约束→行为→数量/成本"链，链上每一环留痕进 transform_chain。

拍板点2（2026-09-16 探讨采纳）：区间端点必须挂证据——
端点取值依据（研究机构测算/政策量化目标/历史极值）进 evidence_ids，
挂不上证据的部分一律进 unquantifiable，禁止 LLM 定数。

certainty → 区间宽度/confidence 映射读 L1 config（shock_transform section）：
    enforced   宽度×1.0，confidence≥mid
    effective  宽度×1.5，confidence=mid
    announced  宽度×2.0，confidence=low（铁律：仅倡议禁止按强制标准处理）

事件语义推导（2026-09-28 新增，infer_event_semantics）：
    "通威减产20%，为什么对价格利空？"——此前 S1 的 shock_type 与
    direction 都是调用方硬编码（PRICE / -1），"减产"既没被识别为
    数量冲击、方向也没推导过，报告里的"利空"只是默认值。
    本判据把"事件文本 → (冲击类型, 方向, 依据)"做成声明式规则表：
    - 词表按最长匹配遮蔽（"价格下跌"优先于"价格"），冲突可检出；
    - direction 语义承 L0 约定乙：对 target_segment 环节的利好/利好，
      **不是价格涨跌**（供给收缩 → 环节价格上行 → 环节利好 = +1）；
    - 推不出唯一结论 → 返回 None + 原因，由调用方如实声明，禁止硬凑。

依赖：L0 / L3._base / 标准库。不 import 其他 Skill（接力棒由状态机转手）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from L0.enums import (
    Certainty,
    Confidence,
    ShockPath,
    ShockType,
)
from L0.event import EventCard
from L0.shock import ShockVector, UnquantifiablePart
from L3._base import SkillResult, ConfigError, load_thresholds

__all__ = [
    "quantify",
    "interval_from_evidence",
    "infer_event_semantics",
    "EventSemantics",
]

#: 单位归一约定：幅度单位里的"%"与"pp"不换算（调用方保证口径一致），
#: 本 Skill 只负责区间运算与置信度规则。


# ======================================================================
# 事件语义推导（方向 + 冲击类型）
# ======================================================================

@dataclass(frozen=True)
class EventSemantics:
    """事件语义推导结果。

    shock_type: 推断的冲击类型（None = 无法判定）
    direction:  对 target_segment 的利好/利空（+1/-1；None = 无法判定）
              ——承 L0 约定乙：不是价格涨跌，是"对目标环节利空利好"
    basis:      依据文本（命中的规则描述，进 transform_chain 与报告）
    rule_id:    命中规则 id（trace 可查）
    """

    shock_type: ShockType | None
    direction: int | None
    basis: str
    rule_id: str


#: 语义规则表（声明式；text 命中任一 keyword 即算命中）。
#: 字段：rule_id / keywords / shock_type / direction / basis。
#: direction 语义 = 对 target_segment 环节的影响（供给收缩→环节利好=+1）。
#: 顺序无关——按命中关键词长度取最长者（"价格下跌"遮蔽"价格"类短词）。
_SEMANTIC_RULES: tuple[dict, ...] = (
    # ---- 供给收缩：减产/限产/停产/去产能 → 环节供给减少 → 价格上行 → 利好 ----
    {
        "rule_id": "supply_contraction",
        "keywords": ("减产", "限产", "停产", "检修", "产能出清", "去产能",
                     "供给收缩", "限电", "能耗双控", "收储"),
        "shock_type": ShockType.QUANTITY,
        "direction": 1,
        "basis": "供给收缩类事件（减产/限产/去产能）：环节供给减少 → "
                 "环节价格上行 → 对目标环节利好",
    },
    # ---- 挺价/自律类政策：反内卷/价格自律 → 价格底部抬升 → 利好 ----
    # （与"减产"分开：本类直接作用于价格，事件数值可视为价格目标）
    {
        "rule_id": "price_support_policy",
        "keywords": ("反内卷", "自律", "不低于成本", "不低于完全成本",
                     "挺价", "保价", "抵制低价", "价格秩序"),
        "shock_type": ShockType.PRICE,
        "direction": 1,
        "basis": "行业挺价/自律类政策（反内卷/价格自律/不低于成本）："
                 "价格底部抬升 → 对目标环节利好（价格上行）",
    },
    # ---- 供给扩张：扩产/复产/投产/产能释放 → 环节供给增加 → 利空 ----
    {
        "rule_id": "supply_expansion",
        "keywords": ("扩产", "复产", "投产", "达产", "产能释放", "新增产能",
                     "供给回升", "扩能"),
        "shock_type": ShockType.QUANTITY,
        "direction": -1,
        "basis": "供给扩张类事件（扩产/复产/投产）：环节供给增加 → "
                 "环节价格承压 → 对目标环节利空",
    },
    # ---- 需求端扩张：需求增长/装机超预期/抢装 → 需求拉动 → 利好 ----
    {
        "rule_id": "demand_expansion",
        "keywords": ("需求增长", "需求超预期", "抢装", "装机超预期",
                     "需求回暖", "订单增长", "需求旺盛"),
        "shock_type": ShockType.QUANTITY,
        "direction": 1,
        "basis": "需求扩张类事件：下游需求增加 → 环节景气上行 → 对目标环节利好",
    },
    # ---- 需求端收缩：需求下滑/装机下滑/退坡 → 需求拉动转弱 → 利空 ----
    {
        "rule_id": "demand_contraction",
        "keywords": ("需求下滑", "需求萎缩", "装机下滑", "退坡", "需求走弱",
                     "订单下滑"),
        "shock_type": ShockType.QUANTITY,
        "direction": -1,
        "basis": "需求收缩类事件：下游需求减少 → 环节景气承压 → 对目标环节利空",
    },
    # ---- 价格上行（含涨价函）→ 环节价格直接受益 → 利好 ----
    {
        "rule_id": "price_up",
        "keywords": ("价格上涨", "涨价", "提价", "价格上调", "报价上调",
                     "价格反弹", "价格上浮", "价格上行", "价格走强"),
        "shock_type": ShockType.PRICE,
        "direction": 1,
        "basis": "价格上行类事件：环节价格直接上升 → 对目标环节利好",
    },
    # ---- 价格下行（含降价函/价格战）→ 环节价格直接受损 → 利空 ----
    {
        "rule_id": "price_down",
        "keywords": ("价格下跌", "降价", "跌价", "价格下调", "报价下调",
                     "价格战", "价格回落", "价格下行", "价格走弱", "价格下浮"),
        "shock_type": ShockType.PRICE,
        "direction": -1,
        "basis": "价格下行类事件：环节价格直接下降 → 对目标环节利空",
    },
    # ---- 成本上行：电价/税费/原料成本上升 → 环节成本抬升 → 利空 ----
    {
        "rule_id": "cost_up",
        "keywords": ("电价上涨", "电费上涨", "成本上升", "成本上涨",
                     "税负增加", "退税取消", "关税加征", "原料涨价"),
        "shock_type": ShockType.COST,
        "direction": -1,
        "basis": "成本上行类事件：环节成本抬升 → 毛利承压 → 对目标环节利空",
    },
    # ---- 成本下行：降本/电价下调/减税 → 环节成本改善 → 利好 ----
    {
        "rule_id": "cost_down",
        "keywords": ("成本下降", "降本", "电价下调", "减税", "退税增加",
                     "原料降价"),
        "shock_type": ShockType.COST,
        "direction": 1,
        "basis": "成本下行类事件：环节成本改善 → 毛利受益 → 对目标环节利好",
    },
)


def infer_event_semantics(
    event: EventCard,
    explicit_shock_type: ShockType | None = None,
    explicit_direction: int | None = None,
) -> EventSemantics:
    """事件文本 → (冲击类型, 对目标环节方向) 的规则推导。

    参数
    ----
    explicit_* : 调用方显式声明（CLI/事件卡），优先级最高——
        显式给的部分直接用，不给的部分才推导（部分覆盖合法）。

    匹配规则（声明式，可审查）：
    1. 候选文本 = 事件标题 + 事件类型 + 描述 + 携带数值的标签
       （EventNumber.label，如"涨价幅度"——事件数值的语义常在这里）；
    2. 每条规则的 keywords 与文本做子串匹配，**取最长命中者**——
       "价格下跌"（4 字）遮蔽"价格"类（2 字）的同段匹配；
    3. 命中多条可解释规则且 (shock_type, direction) 不一致 → 冲突，
       返回 None + 冲突说明（禁止在歧义上硬选）；
    4. 零命中 → 返回 None + "无可识别规则"（调用方如实声明，禁止默认值）。

    返回 EventSemantics；shock_type/direction 为 None 表示无法判定。
    """
    labels = [getattr(kn, "label", "") for kn in
              (getattr(event, "key_numbers", None) or ())]
    text = " ".join(filter(None, (
        getattr(event, "title", ""),
        getattr(event, "event_type", ""),
        getattr(event, "description", ""),
        *labels,
    )))

    # 收集所有规则的最长命中
    hits: list[tuple[int, str, dict]] = []   # (关键词长度, 关键词, 规则)
    for rule in _SEMANTIC_RULES:
        best_len, best_kw = 0, ""
        for kw in rule["keywords"]:
            if kw in text and len(kw) > best_len:
                best_len, best_kw = len(kw), kw
        if best_len:
            hits.append((best_len, best_kw, rule))

    # 按最长命中排序，取最长者；与最长者 (type, direction) 不一致的
    # 同长度命中视为歧义（不硬选）。
    infer_type: ShockType | None = None
    infer_dir: int | None = None
    rule_id = "no_match"
    basis = "事件描述中未见可识别的冲击语义——无法判定冲击类型与方向"
    hits.sort(key=lambda h: -h[0])
    if hits:
        top_len, top_kw, top_rule = hits[0]
        same = [h for h in hits if h[0] == top_len]
        pairs = {(r["shock_type"], r["direction"]) for _, _, r in same}
        if len(pairs) > 1:
            # 冲突文案同样不带机器术语（rule_id 留在返回值供 trace）
            desc = "、".join(kw for _, kw, _ in same)
            rule_id = "conflict"
            basis = (f"事件描述同时包含方向相反的信号（{desc}）——"
                     "存在歧义，需要显式声明冲击方向或类型后重跑")
        else:
            infer_type, infer_dir = top_rule["shock_type"], top_rule["direction"]
            rule_id = "ok"
            # 展示文案不含规则 id/关键词等机器术语（2026-09-30 用户反馈
            # "命中规则「price_up」（关键词：涨价）"属机器话术泄露）——
            # 判定依据用自然语言表述，rule_id 仍保留在返回值里供 trace 追溯。
            basis = top_rule["basis"]
            # 遮蔽说明：更短信号且判定不同者不参与判定（如实记录，信息项）
            shorter_diff = [
                h for h in hits if h[0] < top_len
                and (h[2]["shock_type"], h[2]["direction"])
                != (infer_type, infer_dir)]
            if shorter_diff:
                basis += (f"；另有较弱信号（{'、'.join(kw for _, kw, _ in shorter_diff)}）"
                          "因表述更泛，未参与本次判定")

    shock_type = explicit_shock_type or infer_type
    direction = explicit_direction if explicit_direction is not None else infer_dir
    if explicit_shock_type is not None or explicit_direction is not None:
        basis = "依据调用方显式声明；语义推导参考：" + basis
        rule_id = rule_id + "+explicit"

    return EventSemantics(shock_type, direction, basis, rule_id)


def interval_from_evidence(
    point_estimate: float,
    base_width_pct: float,
    certainty: Certainty,
    thresholds: dict,
) -> tuple[float, float]:
    """单点证据 → 按 certainty 规则膨胀为区间。

    base_width_pct: 证据本身支持的基础半宽（如 ±5.0）；
    certainty_map 的 width_multiplier 作用其上；再受 min_interval_width_pct
    下限保护（审慎原则：单点证据强行窄区间会高估精度）。
    """
    st = thresholds.get("shock_transform") or {}
    cmap = st.get("certainty_map") or {}
    rule = cmap.get(certainty.value)
    if rule is None:
        raise ConfigError(
            f"certainty_map 缺 {certainty.value!r} 档（L1 config 不完整）"
        )
    mult = float(rule["width_multiplier"])
    half = base_width_pct * mult
    min_half = float(st.get("min_interval_width_pct", {}).get("value", 0.0))
    half = max(half, min_half)
    return (point_estimate - half, point_estimate + half)


def _confidence_for(certainty: Certainty, thresholds: dict) -> Confidence:
    st = thresholds.get("shock_transform") or {}
    rule = (st.get("certainty_map") or {}).get(certainty.value)
    if rule is None:
        raise ConfigError(f"certainty_map 缺 {certainty.value!r} 档")
    return Confidence(rule["confidence"])


def quantify(
    event: EventCard,
    shock_type: ShockType | None,
    direction: int | None,
    point_estimate: float | None,
    base_width_pct: float,
    target_segment: str,
    evidence_ids: Sequence[str],
    transform_chain: Sequence[str] | None = None,
    magnitude_unit: str = "%",
    caliber: str = "not_applicable",
    unquantifiable_extra: Sequence[UnquantifiablePart] = (),
    thresholds: dict | None = None,
    shock_id: str = "SH001",
) -> SkillResult:
    """事件 → 冲击向量的判断入口（S1 调用）。

    参数
    ----
    shock_type     : 冲击类型；None = 语义无法判定 → 如实声明不产向量
    direction      : 对 target_segment 的利好/利空；None 同上
                     （2026-09-28：两者不再容忍调用方默认值——见 infer_event_semantics）
    point_estimate : 幅度点估计。None = 无法量化（直接全量进 unquantifiable）
    base_width_pct : 证据支持的基础半宽（如 ±5）。区间 = 点 ± 基础半宽 × certainty 倍数
    evidence_ids   : 幅度取值依据（拍板点2：端点证据必挂，空则拒绝产向量）

    返回 SkillResult，result 字段即 ShockVector（L0 契约结构）。
    """
    th = thresholds or {}
    if not th:
        raise ConfigError("quantify 需要 thresholds（L1/config/thresholds.yaml）")

    # ---- 证据纪律：无证据不给量化（哪怕定性）----
    if not evidence_ids:
        raise ConfigError(
            "幅度区间端点必须挂证据（拍板点2）：evidence_ids 为空，"
            "无法量化部分请进 unquantifiable 而非硬凑区间"
        )

    # ---- 语义完备性（2026-09-28）：类型/方向未判定 → 如实声明，禁止默认值 ----
    if shock_type is None or direction is None:
        missing: list[str] = []
        if shock_type is None:
            missing.append("冲击类型")
        if direction is None:
            missing.append("方向")
        return SkillResult(
            result=None,
            formula="无法量化：类型/方向未判定——如实声明（禁止默认值硬凑）",
            assumptions=("事件语义推导未命中规则或存在歧义",),
            evidence_ids=tuple(evidence_ids),
            confidence=Confidence.LOW,
            insufficient=tuple(missing),
        )

    # ---- 转换路径判定 ----
    direct_types = {ShockType.PRICE}
    path = ShockPath.DIRECT if shock_type in direct_types else ShockPath.CONSTRAINT_CHAIN
    chain = list(transform_chain or [])
    if not chain:
        # L0 要求 transform_chain ≥1 条：直接路径也留来源痕
        chain = [f"直接路径：{shock_type.zh}幅度取自证据（价格序列/成本数据）"]
    elif path == ShockPath.CONSTRAINT_CHAIN and len(chain) == 1:
        chain.insert(0, f"{event.event_type} → 行为响应 → {shock_type.zh}")

    # ---- 无法量化的部分 ----
    unq: list[UnquantifiablePart] = list(unquantifiable_extra)
    if point_estimate is None:
        unq.append(UnquantifiablePart(
            aspect=f"{event.event_type} 的 {shock_type.zh}幅度",
            reason="无可挂证据的量化依据（语料无测算/无先例）",
            treatment="列入边界声明，仅方向性提示，不进测算",
        ))
        result = None
        formula = "无法量化：如实声明 unquantifiable，禁止硬凑数字"
        return SkillResult(
            result=result, formula=formula,
            assumptions=("事件类型与方向已识别，幅度不可量化",),
            evidence_ids=tuple(evidence_ids),
            confidence=Confidence.LOW,
            insufficient=("point_estimate",),
        )

    # ---- 区间与置信度 ----
    low, high = interval_from_evidence(
        point_estimate, base_width_pct, event.certainty, th
    )
    conf = _confidence_for(event.certainty, th)

    sv = ShockVector(
        id=shock_id,
        event_id=event.id,
        shock_type=shock_type,
        target_segment=target_segment,
        direction=direction,
        magnitude_low=low,
        magnitude_high=high,
        magnitude_unit=magnitude_unit,
        caliber=caliber,
        confidence=conf,
        transform_chain=chain,
        transform_path=path,
        evidence_ids=list(evidence_ids),
        unquantifiable=unq,
    )
    return SkillResult(
        result=sv,
        formula=(
            f"区间 = {point_estimate} ± {base_width_pct}×{event.certainty.value}宽度倍数"
            f"（certainty 映射读 config）；confidence={conf.value}"
        ),
        assumptions=(
            f"事件确定性 = {event.certainty.zh}",
            f"转换路径 = {path.zh}",
        ),
        evidence_ids=tuple(evidence_ids),
        confidence=conf,
        insufficient=(),
    )

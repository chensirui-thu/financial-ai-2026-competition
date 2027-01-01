"""L0/enums.py — L0 契约层公共枚举（v1，2026-09-15 冻结）

实现《L0契约设计.md》§1。单点集中定义全链共用的机器值枚举，
避免各契约重复定义或循环 import。

使用纪律
--------
- 机器值一律 ASCII（announced / fact / A …），用于序列化、trace.jsonl、快照测试断言；
- 每个成员的 ``.zh`` 是中文展示名，仅供 renderer / prompts / 报告展示引用，
  禁止写入任何机器数据（trace、metrics、测试断言）；
- 枚举只做分类，不做打分：分数、权重、阈值一律在 L1/config/thresholds.yaml（L1）；
- 本文件只 import enum 标准库，出现其他 import 即设计违规；
- EventCard.event_type 刻意保持开放词表（str，不用枚举）——
  事件类型词表尚未拍板（见《L0契约设计.md》§10-3），定稿前不做机器约束。

id 前缀规范（全链统一，便于肉眼识别与 S7 汇总）：
EV 事件 / SH 冲击 / E 证据 / ER 证据需求 / CP 传导路径 / FB 反馈环 /
Q 测算 / CL 陈述 / GAP 数据缺口。
"""

from enum import Enum

__all__ = [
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
]


class L0Enum(str, Enum):
    """L0 枚举基类：成员写作 ``NAME = (机器值, 中文展示名)``。

    序列化与相等比较均按 str 机器值进行；``.zh`` 仅为展示属性。
    """

    def __new__(cls, value: str, zh: str = ""):
        obj = str.__new__(cls, value)
        obj._value_ = value
        obj.zh = zh
        return obj


class Certainty(L0Enum):
    """事件确定程度。S0 产出 → S1 映射冲击置信度与区间宽度 → S7 边界声明。

    "仅倡议"类事件量化时必须给宽区间 + 低置信度，禁止按强制标准处理。
    """

    ANNOUNCED = ("announced", "已公告（无强制力）")
    EFFECTIVE = ("effective", "已生效")
    ENFORCED = ("enforced", "强制执行")


class Reversibility(L0Enum):
    """事件可逆性。S0 产出 → S7 适用边界声明。"""

    HIGH = ("high", "高（易撤销/易回摆）")
    MID = ("mid", "中")
    LOW = ("low", "低（不可逆/沉没）")


class ClaimType(L0Enum):
    """三标类型。全链每条 Claim 必带 claim_type。

    "fact 必须挂证据、inference 必须挂方法/判据"的强制校验在 L6 断言实现，
    L0 只保证字段存在。
    """

    FACT = ("fact", "事实")
    INFERENCE = ("inference", "推论")
    OPINION = ("opinion", "观点")


class EvidenceLevel(L0Enum):
    """证据分级。级别判定标准由 L1/corpus/index.csv 规范（模块1）执行，
    L0 只承运。"""

    A = ("A", "A级·一手（公告/政府文件原文）")
    B = ("B", "B级·二手（定期报告/行业数据/官方统计）")
    C = ("C", "C级·三手（研报/媒体报道）")


class ShockType(L0Enum):
    """冲击类型。S1 产出，对应 shock_transform 的三条转换路径。"""

    PRICE = ("price", "价格冲击")
    QUANTITY = ("quantity", "数量冲击")
    COST = ("cost", "成本冲击")


class ShockPath(L0Enum):
    """冲击转换路径。政策类走约束链时，ShockVector.transform_chain 须逐环留痕。"""

    DIRECT = ("direct", "直接路径（价格直接冲击）")
    CONSTRAINT_CHAIN = ("constraint_chain", "约束链路径（政策约束→行为→数量/成本）")


class Direction(L0Enum):
    """传导方向（三维之"方向"）。S4 产出。"""

    COST_PUSH = ("cost_push", "成本推动")
    DEMAND_PULL = ("demand_pull", "需求拉动")
    SUBSTITUTION = ("substitution", "替代")


class Horizon(L0Enum):
    """时间层（三维之"时间"）。切分与 skills/horizon_layer 一致。

    若调整分界月数，只改此处 zh 注释与 L1 配置，不动结构。
    同一冲击在不同 horizon 允许方向相反——这是合法数据，禁止抹平。
    """

    SHORT = ("short", "短期（0-3月）")
    MID = ("mid", "中期（3-18月）")
    LONG = ("long", "长期（18月+）")


class AnalysisLevel(L0Enum):
    """分析层级（三维之"层级"）。S4 产出。"""

    SEGMENT = ("segment", "环节级")
    FIRM = ("firm", "企业级")


class ImpactSign(L0Enum):
    """影响方向。ConductionPath / FirmImpact 使用。"""

    POSITIVE = ("positive", "利好")
    NEGATIVE = ("negative", "利空")
    MIXED = ("mixed", "分化")
    UNCERTAIN = ("uncertain", "不确定")


class Intensity(L0Enum):
    """影响/环强度档位。规则化打分在 Skill（读 L1 阈值），此处只承运档位。"""

    HIGH = ("high", "强")
    MID = ("mid", "中")
    LOW = ("low", "弱")


class FeedbackType(L0Enum):
    """反馈环类型。skills/feedback_loop 三条环，S4 产出。"""

    DEMAND_BACKLASH = ("demand_backlash", "需求反噬")
    SUPPLY_BACKLASH = ("supply_backlash", "供给反噬")
    SUBSTITUTION_BACKLASH = ("substitution_backlash", "替代反噬")


class ParamStatus(L0Enum):
    """参数校准状态。L1/params/ 与 ParamUsage 共用。

    语义（2026-09-25 修订）：状态是**标记**，闸门对准"没数据"——
    - calibrated / prior_uncalibrated（有值）→ 可进测算，状态原样进
      快照由报告披露（prior = "来源偏弱、待补硬证据"的标记）；
    - UNCALIBRATED（value=null / 缺条目）→ 被 S5 调用时拒绝计算并报错——
      该判断在 tools/chain_query 查询入口与 L6 断言实现，不在此处。

    展示文案（2026-09-30 用户反馈"嵌套括号串"）：zh 全名用于契约与
    机器值；报告正文走 L5.display.STOCK_STATUS_SHORT（单层括号、无
    套娃）——两套文案分工固定，不要在 zh 里塞注释性括号。
    """

    CALIBRATED = ("calibrated", "已校准")
    PRIOR_UNCALIBRATED = ("prior_uncalibrated", "先验值待校准")
    UNCALIBRATED = ("uncalibrated", "无可用值")


class QuantMethod(L0Enum):
    """测算方法（S5）。MVP 必保 SENSITIVITY / SCENARIO / FINANCIAL_CHECK。"""

    SENSITIVITY = ("sensitivity", "敏感性分析")
    SCENARIO = ("scenario", "情景组合")
    ELASTICITY = ("elasticity", "弹性测算")
    ANALOGY = ("analogy", "历史类比")
    FINANCIAL_CHECK = ("financial_check", "财务验证")


class Confidence(L0Enum):
    """置信度。ShockVector / QuantResult / Report 核心结论使用。

    与 event.certainty 的映射规则在 skills/shock_transform 与 L1 配置，不在 L0。
    """

    HIGH = ("high", "高")
    MID = ("mid", "中")
    LOW = ("low", "低")

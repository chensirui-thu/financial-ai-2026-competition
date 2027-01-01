"""L5/display.py — 展示名解析与数字格式化（给报告"说人话"用）

2026-09-26 新增（用户反馈："报告要像研报，别输出 polysilicon 这种变量标签，
数字别带浮点噪声"）。

职责边界（重要）：
- 本模块只在**展示层**使用（报告正文、LLM 输入、渲染附录）；
- 结构化字段（Claim.evidence_ids、QuantResult.params_used.param_key、
  Context 里的各类 id）**一律保持机器值不变**——证据锚点、trace、
  bundle.json 的可机读性与可追溯性不能因展示而破坏；
- 找不到中文名时**优雅降级**（保留原值），不抛错、不伪造名字。

数据来源：L2 ChainQuery（环节中文名来自 L1/chains 拓扑）。
"""

from __future__ import annotations

from typing import Any

__all__ = [
    "DisplayNamer", "fmt_num", "fmt_range", "fmt_param_value",
    "fmt_status_short", "fmt_certainty_short", "STOCK_STATUS_SHORT",
    "CERTAINTY_SHORT",
]

#: 参数后缀 → 中文名（拼键末段）
_PARAM_SUFFIX_ZH = {
    "cost_share": "成本占比",
    "pass_through": "价格传导系数",
    "cr5": "集中度（CR5）",
    "capacity_build_months": "产能建设周期",
    "capacity_release_lag_months": "产能释放时滞",
    "silver_per_cell": "单位银耗",
    "demand_price_elasticity": "需求价格弹性",
    "trigger_price_rise_threshold": "涨价触发阈值",
    "time_lag": "传导时滞",
    "expansion_trigger_margin": "扩产触发毛利率",
    "double_glass_penetration_growth": "双玻渗透率增速",
}

#: 边关系 → 中文
_RELATION_ZH = {
    "material_input": "物料投入",
    "demand_feedback": "需求反馈",
    "capacity_response": "产能响应",
    "substitution_candidate": "替代候选",
}

#: 环路名 → 中文（loop: 拼键中间段）
_LOOP_ZH = {
    "demand_backlash": "需求反噬环",
    "supply_backlash": "供给反噬环",
    "substitution_backlash": "替代反噬环",
}

#: 参数状态 → 报告用短名（单层括号、无套娃——2026-09-30 用户反馈
#: "（先验值（未校准）·无证据溯源）"这类嵌套括号串是机器话术泄露）
STOCK_STATUS_SHORT = {
    "calibrated": "已校准",
    "prior_uncalibrated": "先验值待校准",
    "uncalibrated": "无可用值",
}

#: 事件确定性 → 括号内短名（2026-09-30 去嵌套专用）
#: certainty.zh 全名含括号（"已公告（无强制力）"），套进外层括号即嵌套
#: （"…（政策发布，已公告（无强制力））"）——短名用顿号分隔，可安全内嵌。
CERTAINTY_SHORT = {
    "announced": "已公告、无强制力",
    "effective": "已生效",
    "enforced": "强制执行",
}


class DisplayNamer:
    """环节 id → 中文名解析器（包 ChainQuery；查不到原样返回）。

    用法示例（环节 id 为运行期变量，非字面量）：
        namer = DisplayNamer(cq)
        namer.seg(sid)        -> 该环节的中文名（如 "多晶硅"）
        namer.param(key)      -> "多晶硅→硅片 成本占比"
        namer.chain([s1, s2]) -> "多晶硅 → 硅片"
    """

    def __init__(self, chain_query: Any | None = None):
        self._cq = chain_query
        self._cache: dict[str, str] = {}

    def seg(self, seg_id: str) -> str:
        """环节 id → 中文名（查不到返回原 id）。"""
        if seg_id in self._cache:
            return self._cache[seg_id]
        name = seg_id
        if self._cq is not None:
            try:
                try:
                    name = self._cq.get_segment(seg_id).name
                except Exception:  # noqa: BLE001 —— 跨链兜底扫描
                    for cid in getattr(self._cq, "chain_ids", []):
                        try:
                            name = self._cq.get_segment(seg_id, chain_id=cid).name
                            break
                        except Exception:  # noqa: BLE001
                            continue
            except Exception:  # noqa: BLE001
                name = seg_id
        self._cache[seg_id] = name
        return name

    def param(self, param_key: str) -> str:
        """参数键 → 中文描述（解析失败返回原键）。

        例（键为运行期数据）：
            edge:<甲>-><乙>.cost_share  →  "甲→乙 成本占比"
            segment:<某环节>.cr5        →  "某环节 集中度（CR5）"
            loop:<环类型>.time_lag      →  "需求反噬环 传导时滞"
        """
        try:
            prefix, rest = param_key.split(":", 1)
            path, _, suffix = rest.rpartition(".")
            suffix_zh = _PARAM_SUFFIX_ZH.get(suffix, suffix)
            if prefix == "edge":
                a, _, b = path.partition("->")
                return f"{self.seg(a)}→{self.seg(b)} {suffix_zh}"
            if prefix == "segment":
                return f"{self.seg(path)} {suffix_zh}"
            if prefix == "loop":
                return f"{_LOOP_ZH.get(path, path)} {suffix_zh}"
        except Exception:  # noqa: BLE001 —— 展示层不因解析失败中断
            pass
        return param_key

    def chain(self, seg_ids: list[str]) -> str:
        """环节序列 → "甲 → 乙 → 丙"（研报笔法）。"""
        return " → ".join(self.seg(s) for s in seg_ids)

    def relation(self, relation: str | None) -> str:
        return _RELATION_ZH.get(relation or "", relation or "")


# ---------------------------------------------------------------- 数字格式化

def fmt_num(v: float | None, digits: int = 2) -> str:
    """数值 → 人读格式（去掉 -0.09137999999999995 这类浮点噪声）。"""
    if v is None:
        return "（未取得）"
    if isinstance(v, int):
        return str(v)
    s = f"{v:.{digits}f}".rstrip("0").rstrip(".")
    if s in ("", "-0"):
        s = "0"
    return s


def fmt_range(low: float, high: float, unit: str = "", digits: int = 2) -> str:
    """区间 → 人读格式（相等时退化为单值）。"""
    lo, hi = fmt_num(low, digits), fmt_num(high, digits)
    return f"{lo}{unit}" if lo == hi else f"{lo}～{hi}{unit}"


def fmt_param_value(param_key: str, value: float | None) -> str:
    """参数值 → 按参数语义格式化（比率转百分比，时滞带"个月"）。"""
    if value is None:
        return "（未取得）"
    suffix = param_key.rpartition(".")[2]
    if suffix in ("cost_share", "pass_through", "cr5", "expansion_trigger_margin",
                  "double_glass_penetration_growth"):
        return f"{fmt_num(value * 100, 1)}%"
    if suffix in ("capacity_build_months", "capacity_release_lag_months",
                  "time_lag"):
        return f"{fmt_num(value, 0)} 个月"
    if suffix == "trigger_price_rise_threshold":
        return f"{fmt_num(value * 100, 1)}%"
    return fmt_num(value, 3)


def fmt_status_short(status: Any) -> str:
    """参数状态 → 短名（"已校准" / "先验值待校准"）。"""
    v = getattr(status, "value", str(status))
    return STOCK_STATUS_SHORT.get(v, v)


def fmt_certainty_short(certainty: Any) -> str:
    """事件确定性 → 括号内短名（无嵌套；zh 全名含括号不可内嵌）。"""
    v = getattr(certainty, "value", str(certainty))
    return CERTAINTY_SHORT.get(v, getattr(certainty, "zh", v))

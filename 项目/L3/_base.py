"""L3/_base.py — Skill 公共底座：统一返回结构与判档/降级/证据工具

说明书 §2.4 定的统一返回五件套在此落地：
    result / formula / assumptions / evidence_ids / confidence

设计纪律：
- SkillResult 是 frozen dataclass，不进 L0（L0 是跨模块契约；这是模块2
  内部约定，模块3 需要断言时读此结构即可）；
- 判档（band）与置信度（confidence）共用工具函数，避免 11 个 Skill
  各写一套档位逻辑；
- 降级规则单点实现（拍板点1）：可用输入 < evidence_degrade_below 时
  confidence 降一档但不拒绝输出——"数据稀缺给弱结论+标注，不硬凑不摆烂"。

配置读取约定：
- load_thresholds(l1_root) 返回 dict，各 Skill 按需取 section；
- 缺 section / 缺键 → ConfigError（fail-fast，配置错了要炸响）。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

import yaml

from L0.enums import Confidence, Intensity

__all__ = [
    "SkillResult",
    "ConfigError",
    "load_thresholds",
    "load_glossary",
    "band_by_value",
    "degrade_confidence",
    "merge_evidence_ids",
    "confidence_from_status",
]

_CONF_ORDER = {Confidence.HIGH: 2, Confidence.MID: 1, Confidence.LOW: 0}


class ConfigError(Exception):
    """L1 配置缺失或结构非法（fail-fast）。"""


@dataclass(frozen=True)
class SkillResult:
    """11 个 Skill 的统一返回结构（说明书 §2.4 五件套）。

    字段语义：
    - result:       判断主体（数值、区间、档位、结构体——各 Skill 自定义）
    - formula:      判断依据的公式/规则文本（人可读，进 trace 与报告）
    - assumptions:  本次判断用到的假设（每条一句话，S7 边界声明素材）
    - evidence_ids: 引用的 E-id 列表（空 = 无证据，L6 打回）
    - confidence:   置信度档位（数据稀缺时降档，见 degrade_confidence）
    - insufficient: 缺失的输入项说明（缺什么、为什么缺）——"如实声明"载体
    """

    result: Any
    formula: str
    assumptions: tuple[str, ...] = ()
    evidence_ids: tuple[str, ...] = ()
    confidence: Confidence = Confidence.MID
    insufficient: tuple[str, ...] = ()


def load_thresholds(l1_root: str | os.PathLike[str]) -> dict:
    """加载 L1/config/thresholds.yaml。缺文件/非 dict → ConfigError。"""
    path = os.path.join(os.fspath(l1_root), "config", "thresholds.yaml")
    if not os.path.isfile(path):
        raise ConfigError(f"阈值配置不存在: {path}")
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        raise ConfigError(f"阈值配置非 dict: {path}")
    return data


def load_glossary(l1_root: str | os.PathLike[str]) -> dict[str, dict]:
    """加载口径字典 → {term/alias 前缀: 词条 dict}（机器执法匹配表）。

    解析规则与 glossary.yaml 头注释一致：caliber 字符串取第一个括号前
    的整段前缀，必须命中本表键或保留值 not_applicable。
    """
    path = os.path.join(os.fspath(l1_root), "ontology", "glossary.yaml")
    if not os.path.isfile(path):
        raise ConfigError(f"口径字典不存在: {path}")
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    table: dict[str, dict] = {}
    for entry in data.get("terms", []):
        keys = [entry.get("term")] + list(entry.get("aliases") or [])
        for k in keys:
            if k:
                table[k] = entry
    return table


def caliber_prefix(caliber: str) -> str:
    """caliber 取第一个（全角或半角）括号前的整段前缀，去首尾空白。"""
    for i, ch in enumerate(caliber):
        if ch in "（(":
            return caliber[:i].strip()
    return caliber.strip()


def band_by_value(
    value: float,
    low_line: float,
    high_line: float,
) -> Intensity:
    """三档判档：value < low_line → LOW；> high_line → HIGH；否则 MID。

    档线来自 config（带依据），本函数只做比较——判档规则全项目单点。
    """
    if value < low_line:
        return Intensity.LOW
    if value > high_line:
        return Intensity.HIGH
    return Intensity.MID


def degrade_confidence(confidence: Confidence) -> Confidence:
    """置信度降一档（LOW 已到底，保持 LOW）。"""
    order = _CONF_ORDER[confidence]
    if order <= 0:
        return Confidence.LOW
    for c, o in _CONF_ORDER.items():
        if o == order - 1:
            return c
    return Confidence.LOW


def merge_evidence_ids(*groups: Iterable[str]) -> tuple[str, ...]:
    """合并多组 E-id：去重、保序（首个出现位置）。空组忽略。"""
    seen: dict[str, None] = {}
    for g in groups:
        for x in g or ():
            if x not in seen:
                seen[x] = None
    return tuple(seen)


def confidence_from_status(band: Intensity, degrade: bool = False) -> Confidence:
    """档位 → 置信度的默认映射（强档 high / 中档 mid / 弱档 low）。

    degrade=True 时整体降一档（拍板点1：缺数据降级，不拒绝）。
    """
    mapping = {
        Intensity.HIGH: Confidence.HIGH,
        Intensity.MID: Confidence.MID,
        Intensity.LOW: Confidence.LOW,
    }
    c = mapping[band]
    return degrade_confidence(c) if degrade else c

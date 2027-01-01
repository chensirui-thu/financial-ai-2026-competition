# -*- coding: utf-8 -*-
"""tests/test_config_thresholds.py — L1/config/ 阈值配置校验

校验规则（与 thresholds.yaml 头注释铁律一致）：
  1. YAML 可解析，version 存在
  2. 五个消费方 section 齐备（bargaining_power / shock_transform /
     feedback_loop / scenarios / financial_endurance）
  3. 数值条目三件套：value + basis 非空 + evidence_ids 为列表——
     禁止占位数（有值没依据直接 FAIL）
  4. 主观赋值强制披露：basis 含"主观"二字的条目必须
     disclosure_required: true
  5. 区间端点有序：value 为 [low, high] 的条目必须 low < high
  6. 枚举对齐：certainty_map 的键 = L0 Certainty 枚举值域（无多无少）；
     pass_through_bands 的键 ⊆ L0 Intensity 值域
  7. 情景权重和为 1；财务耐力权重和为 1

运行：venv\\Scripts\\python tests\\test_config_thresholds.py（exit 0 = 全过）
"""
import os
import re
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "项目"))

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CFG = os.path.join(ROOT, "项目", "L1", "config", "thresholds.yaml")

results = []


def chk(name, fn):
    try:
        fn()
        results.append(("PASS", name))
    except Exception as e:
        results.append(("FAIL", f"{name}: {type(e).__name__}: {str(e)[:180]}"))


def load_cfg():
    with open(CFG, encoding="utf-8") as f:
        return yaml.safe_load(f)


def find_value_entries(node, path=""):
    """递归找出"数值配置条目"：含 value 键的 dict（含三件套形态）。"""
    if isinstance(node, dict):
        if "value" in node and "basis" in node:
            yield path, node
        for k, v in node.items():
            if isinstance(v, (dict, list)) and k != "value":
                yield from find_value_entries(v, f"{path}.{k}" if path else k)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from find_value_entries(v, f"{path}[{i}]")


def test_parse():
    cfg = load_cfg()
    assert "version" in cfg


def test_sections():
    cfg = load_cfg()
    for sec in ("bargaining_power", "shock_transform", "feedback_loop",
                "scenarios", "financial_endurance"):
        assert sec in cfg, f"缺 section: {sec}"


def test_three_fields():
    cfg = load_cfg()
    entries = list(find_value_entries(cfg))
    assert len(entries) > 0, "未发现任何数值配置条目"
    bad = []
    for path, entry in entries:
        if not str(entry.get("basis", "")).strip():
            bad.append(f"{path}: basis 为空（禁止占位数——有值必须带依据）")
        if not isinstance(entry.get("evidence_ids", None), list):
            bad.append(f"{path}: evidence_ids 缺失或非列表")
    assert not bad, "\n  ".join(bad)
    print(f"      信息: 共 {len(entries)} 个数值条目全部带依据")


def test_disclosure():
    cfg = load_cfg()
    violations = []
    # 显式三件套条目
    for path, entry in find_value_entries(cfg):
        if "主观" in str(entry.get("basis", "")) and not entry.get("disclosure_required"):
            violations.append(f"{path}: basis 含'主观'但未标 disclosure_required")
    # weights 类（basis 挂在 weights dict 上）
    w = cfg.get("scenarios", {}).get("weights", {})
    if "主观" in str(w.get("basis", "")) and not w.get("disclosure_required"):
        violations.append("scenarios.weights: 主观赋值未标 disclosure_required")
    fe_w = cfg.get("financial_endurance", {}).get("weights", {})
    if "主观" in str(fe_w.get("basis", "")) and not fe_w.get("disclosure_required"):
        violations.append("financial_endurance.weights: 主观赋值未标 disclosure_required")
    assert not violations, "\n  ".join(violations)


def test_interval_order():
    cfg = load_cfg()
    bad = []
    for path, entry in find_value_entries(cfg):
        v = entry["value"]
        if isinstance(v, list) and len(v) == 2 and all(isinstance(x, (int, float)) for x in v):
            if not v[0] < v[1]:
                bad.append(f"{path}: 区间倒置 {v}")
    assert not bad, "\n  ".join(bad)


def test_enum_alignment():
    from L0 import Certainty, Intensity
    cfg = load_cfg()
    cm = cfg.get("shock_transform", {}).get("certainty_map", {})
    cert_vals = {c.value for c in Certainty}
    assert set(cm) == cert_vals, \
        f"certainty_map 键与 L0 Certainty 不一致: {set(cm) ^ cert_vals}"
    bands = cfg.get("bargaining_power", {}).get("pass_through_bands", {})
    intensity_vals = {i.value for i in Intensity}
    bad = [k for k in bands if k not in intensity_vals]
    assert not bad, f"pass_through_bands 键非 L0 Intensity 值: {bad}"
    # confidence 档位值也须对齐 L0 Confidence
    from L0 import Confidence
    conf_vals = {c.value for c in Confidence}
    for k, m in cm.items():
        assert m.get("confidence") in conf_vals, \
            f"certainty_map.{k}.confidence 非法: {m.get('confidence')}"


def test_weights_sum():
    cfg = load_cfg()
    w = cfg.get("scenarios", {}).get("weights", {})
    total = w.get("optimistic", 0) + w.get("neutral", 0) + w.get("pessimistic", 0)
    assert abs(total - 1.0) < 1e-9, f"情景权重和为 {total}，应为 1"
    fe = cfg.get("financial_endurance", {}).get("weights", {})
    # 注意排除 bool：Python 中 isinstance(True, int) 为真，
    # disclosure_required: true 会被误当权重加进去
    total2 = sum(v for k, v in fe.items()
                 if isinstance(v, (int, float)) and not isinstance(v, bool))
    assert abs(total2 - 1.0) < 1e-9, f"财务耐力权重和为 {total2}，应为 1"


chk("YAML 可解析+version 存在", test_parse)
chk("五个消费方 section 齐备", test_sections)
chk("数值条目三件套（value+basis+evidence_ids，禁占位数）", test_three_fields)
chk("主观赋值强制披露 disclosure_required", test_disclosure)
chk("区间端点有序（low < high）", test_interval_order)
chk("枚举对齐（Certainty/Intensity/Confidence 与 L0）", test_enum_alignment)
chk("权重归一（情景 1.0 / 财务耐力 1.0）", test_weights_sum)

fails = [n for s, n in results if s == "FAIL"]
for s, n in results:
    print(s, n)
print(f"TOTAL: {len(results)}  FAIL: {len(fails)}")
sys.exit(1 if fails else 0)

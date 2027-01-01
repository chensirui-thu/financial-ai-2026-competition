# -*- coding: utf-8 -*-
"""tests/test_ontology_glossary.py — L1/ontology/ 口径字典校验

校验规则（与 glossary.yaml 头注释约定一致）：
  1. YAML 可解析，terms 非空，term_id/term/dimension/definition/vs/
     warning/source/evidence_ids 字段齐备
  2. term_id 唯一且 snake_case；term 中文唯一；aliases 不与任何 term/alias 撞车
  3. dimension 在固定维度集内（cost/capacity/volume/price/share/
     consumption/lag/elasticity/margin/penetration）
  4. 机器执法核心：params 全部 caliber 字段按"括号前前缀"解析，
     必须命中 glossary 的 term/alias 之一或等于 not_applicable
  5. 保留值检查：not_applicable 不能被任何词条占用
  6. 关键词覆盖检查：chains/params 已使用的口径关键词在 glossary 有词条
     （信息项——防止新增口径忘了建词条）

运行：venv\\Scripts\\python tests\\test_ontology_glossary.py（exit 0 = 全过）
"""
import os
import re
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "项目"))

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GLOSSARY = os.path.join(ROOT, "项目", "L1", "ontology", "glossary.yaml")
PARAM_DIR = os.path.join(ROOT, "项目", "L1", "params")

VALID_DIMENSIONS = {
    "cost", "capacity", "volume", "price", "share",
    "consumption", "lag", "elasticity", "margin", "penetration",
}
RESERVED = {"not_applicable"}

results = []


def chk(name, fn):
    try:
        fn()
        results.append(("PASS", name))
    except Exception as e:
        results.append(("FAIL", f"{name}: {type(e).__name__}: {str(e)[:160]}"))


def load_glossary():
    with open(GLOSSARY, encoding="utf-8") as f:
        return yaml.safe_load(f)


def iter_param_files():
    if not os.path.isdir(PARAM_DIR):
        return
    for fn in os.listdir(PARAM_DIR):
        if fn.endswith(".yaml"):
            with open(os.path.join(PARAM_DIR, fn), encoding="utf-8") as f:
                yield fn, yaml.safe_load(f)


def caliber_prefix(caliber: str) -> str:
    """解析规则：取第一个括号（全角或半角）之前的整段前缀，去首尾空白。"""
    for stop in ("（", "("):
        idx = caliber.find(stop)
        if idx >= 0:
            caliber = caliber[:idx]
    return caliber.strip()


def test_parse_and_fields():
    g = load_glossary()
    terms = g["terms"]
    assert len(terms) > 0
    for t in terms:
        for k in ("term_id", "term", "dimension", "definition", "vs", "warning", "source", "evidence_ids"):
            assert k in t, f"词条缺字段 {k}: {t.get('term_id')}"
        assert isinstance(t.get("aliases", []), list)


def test_unique_keys():
    g = load_glossary()
    ids = [t["term_id"] for t in g["terms"]]
    names = [t["term"] for t in g["terms"]]
    assert len(ids) == len(set(ids)), "term_id 重复"
    assert len(names) == len(set(names)), "term 中文重复"
    # aliases 不与任何 term/alias 撞车
    all_names = set(names)
    seen_alias = set()
    for t in g["terms"]:
        for a in t.get("aliases", []):
            assert a not in all_names, f"alias {a!r} 与 term 撞车"
            assert a not in seen_alias, f"alias {a!r} 重复"
            seen_alias.add(a)


def test_term_id_style():
    g = load_glossary()
    for t in g["terms"]:
        assert re.fullmatch(r"[a-z][a-z0-9_]*", t["term_id"]), \
            f"term_id 命名不规范（snake_case）: {t['term_id']}"


def test_dimensions():
    g = load_glossary()
    for t in g["terms"]:
        assert t["dimension"] in VALID_DIMENSIONS, \
            f"dimension 非法: {t['dimension']}（词条 {t['term_id']}）"


def test_reserved_not_taken():
    g = load_glossary()
    for t in g["terms"]:
        for key in ("term",):
            assert t[key] not in RESERVED, f"保留值 {t[key]!r} 被词条占用"
        for a in t.get("aliases", []):
            assert a not in RESERVED, f"保留值 {a!r} 被 alias 占用"


def test_params_caliber_resolvable():
    """机器执法核心：params 每条 caliber 的括号前前缀必须命中词条。"""
    g = load_glossary()
    known = {t["term"] for t in g["terms"]}
    for t in g["terms"]:
        known.update(t.get("aliases", []))
    unresolved = []
    n = 0
    for fname, prm in iter_param_files():
        for section in ("edges", "segments", "loops"):
            for host, params in prm.get(section, {}).items():
                for pname, spec in params.items():
                    caliber = spec.get("caliber", "")
                    n += 1
                    prefix = caliber_prefix(caliber)
                    if prefix in known or prefix in RESERVED:
                        continue
                    unresolved.append(f"{fname} {host}.{pname}: {caliber!r} → 前缀 {prefix!r} 未命中")
    assert not unresolved, "caliber 未命中词条（在 glossary 建词条或改前缀）:\n  " + "\n  ".join(unresolved)
    print(f"      信息: 共解析 {n} 条 caliber，全部命中词条或保留值")


def test_dimension_coverage_info():
    """信息项：glossary 维度覆盖情况。"""
    g = load_glossary()
    dims = {t["dimension"] for t in g["terms"]}
    missing = VALID_DIMENSIONS - dims
    print(f"      信息: 10 个维度已覆盖 {len(dims)} 个，未覆盖: {sorted(missing) if missing else '无'}")


chk("YAML 可解析+词条字段齐备", test_parse_and_fields)
chk("term_id/term/alias 唯一不撞车", test_unique_keys)
chk("term_id 命名规范（snake_case）", test_term_id_style)
chk("dimension 在固定维度集内", test_dimensions)
chk("保留值 not_applicable 未被占用", test_reserved_not_taken)
chk("params 全部 caliber 可解析命中词条（机器执法）", test_params_caliber_resolvable)
chk("维度覆盖统计（信息项）", test_dimension_coverage_info)

fails = [n for s, n in results if s == "FAIL"]
for s, n in results:
    print(s, n)
print(f"TOTAL: {len(results)}  FAIL: {len(fails)}")
sys.exit(1 if fails else 0)

# -*- coding: utf-8 -*-
"""tests/test_chains_topology.py — L1/chains/ 拓扑结构校验

校验规则（与 pv.yaml 头注释的铁律一致）：
  1. YAML 可解析，chain_id/segments/edges 齐备
  2. 环节 id 唯一（seg_* 命名）
  3. 边引用闭合：所有 from/to 都是已定义环节
  4. 主链连通：工业硅沿 material_input 可达电站
  5. 三类反馈结构落点齐备（demand_feedback / capacity_response /
     substitution_candidate 边各至少一条）
  6. 无系数残留（启发式：数字+单位% / pp / 元 / 万吨 / GW ——拓扑层禁止）
  7. L0 对齐：三类 FeedbackLoop 闭合环样例能通过 L0 契约校验，
     且 path 中环节都存在于本拓扑

运行：venv\\Scripts\\python tests\\test_chains_topology.py（exit 0 = 全过）
"""
import os
import re
import sys
from collections import defaultdict, deque

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "项目"))

import yaml  # venv 已装 PyYAML

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHAIN_FILES = {
    "pv": os.path.join(ROOT, "项目", "L1", "chains", "pv.yaml"),
}

results = []


def chk(name, fn):
    try:
        fn()
        results.append(("PASS", name))
    except Exception as e:
        results.append(("FAIL", f"{name}: {type(e).__name__}: {str(e)[:160]}"))


def load_chain(chain_id):
    with open(CHAIN_FILES[chain_id], encoding="utf-8") as f:
        return yaml.safe_load(f)


def test_basic(chain_id):
    def fn():
        d = load_chain(chain_id)
        assert d["chain_id"] == chain_id
        assert isinstance(d["segments"], list) and len(d["segments"]) > 0
        assert isinstance(d["edges"], list) and len(d["edges"]) > 0
        for s in d["segments"]:
            for k in ("id", "name", "position"):
                assert k in s, f"环节缺字段 {k}: {s}"
        for e in d["edges"]:
            for k in ("from", "to", "relation"):
                assert k in e, f"边缺字段 {k}: {e}"
    return fn


def test_unique_ids(chain_id):
    def fn():
        segs = [s["id"] for s in load_chain(chain_id)["segments"]]
        assert len(segs) == len(set(segs)), "环节 id 重复"
        assert all(re.fullmatch(r"seg_[a-z]+", s) for s in segs), "环节 id 命名不规范（seg_小写）"
    return fn


def test_edge_closure(chain_id):
    def fn():
        seg_set = {s["id"] for s in load_chain(chain_id)["segments"]}
        for e in load_chain(chain_id)["edges"]:
            assert e["from"] in seg_set, f"边的 from 未定义: {e['from']}"
            assert e["to"] in seg_set, f"边的 to 未定义: {e['to']}"
    return fn


def test_main_chain(chain_id, src, dst):
    def fn():
        edges = [e for e in load_chain(chain_id)["edges"] if e["relation"] == "material_input"]
        adj = defaultdict(list)
        for e in edges:
            adj[e["from"]].append(e["to"])
        q, seen = deque([src]), {src}
        while q:
            u = q.popleft()
            for v in adj[u]:
                if v not in seen:
                    seen.add(v)
                    q.append(v)
        assert dst in seen, f"主链断裂：{src} 不可达 {dst}"
    return fn


def test_feedback_edges(chain_id):
    def fn():
        rels = {e["relation"] for e in load_chain(chain_id)["edges"]}
        for need in ("demand_feedback", "capacity_response", "substitution_candidate"):
            assert need in rels, f"缺反馈边类型: {need}"
    return fn


def test_no_coefficients(chain_id):
    def fn():
        src = open(CHAIN_FILES[chain_id], encoding="utf-8").read()
        # 启发式：数字 + 计量单位（拓扑层禁止任何系数）
        suspects = [
            l.strip() for l in src.splitlines()
            if re.search(r"[0-9]+(\.[0-9]+)?\s*(%|pp|亿元|万吨|GW)", l)
            # 白名单：产品规格尺寸（182/210）、坩埚寿命工艺描述
            and "182/210" not in l and "坩埚寿命" not in l
        ]
        assert not suspects, f"疑似系数残留（拓扑层禁止，去 params/）: {suspects}"
    return fn


def test_l0_alignment(chain_id):
    def fn():
        from L0 import FeedbackLoop
        seg_set = {s["id"] for s in load_chain(chain_id)["segments"]}
        samples = [
            FeedbackLoop(id="FB001", loop_type="demand_backlash",
                         path=["seg_module", "seg_station", "seg_module"],
                         trigger_condition="t", time_lag="short", strength="mid",
                         self_dissolving=True, evidence_ids=["E001"]),
            FeedbackLoop(id="FB002", loop_type="supply_backlash",
                         path=["seg_polysilicon", "seg_polysilicon"],
                         trigger_condition="t", time_lag="long", strength="high",
                         self_dissolving=True, evidence_ids=["E001"]),
            FeedbackLoop(id="FB003", loop_type="substitution_backlash",
                         path=["seg_backsheet", "seg_glass", "seg_backsheet"],
                         trigger_condition="t", time_lag="mid", strength="low",
                         self_dissolving=False, evidence_ids=["E001"]),
        ]
        for fb in samples:
            for seg in fb.path:
                assert seg in seg_set, f"反馈环引用了拓扑外环节: {seg}"
    return fn


for cid in CHAIN_FILES:
    chk(f"[{cid}] YAML 可解析+字段齐备", test_basic(cid))
    chk(f"[{cid}] 环节 id 唯一且命名规范", test_unique_ids(cid))
    chk(f"[{cid}] 边引用闭合", test_edge_closure(cid))
    chk(f"[{cid}] 主链连通（工业硅→电站）", test_main_chain(cid, "seg_industrialsilicon", "seg_station"))
    chk(f"[{cid}] 三类反馈边齐备", test_feedback_edges(cid))
    chk(f"[{cid}] 无系数残留", test_no_coefficients(cid))
    chk(f"[{cid}] L0 反馈环对齐", test_l0_alignment(cid))

fails = [n for s, n in results if s == "FAIL"]
for s, n in results:
    print(s, n)
print(f"TOTAL: {len(results)}  FAIL: {len(fails)}")
sys.exit(1 if fails else 0)

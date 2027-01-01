# -*- coding: utf-8 -*-
"""tests/test_params_calibration.py — L1/params/ 参数文件校验

校验规则（与 params/pv.yaml 头注释铁律一致）：
  1. YAML 可解析，chain_id 与 chains/ 对应文件一致
  2. 边参数键（edges）全部存在于 chains 拓扑的边集合
  3. 环节参数键（segments）全部存在于 chains 拓扑的环节集合
  4. 反馈环参数键（loops）与 L0 FeedbackType 枚举值域严格对齐
  5. 每个参数五件套齐备（value/status/evidence_ids/as_of/caliber + method）
     且 status 值域与 L0 ParamStatus 枚举严格对齐
  6. 铁律"要么有证据要么是 null"：uncalibrated 必须配 value=null
     且 evidence_ids 为空（禁止占位数混入）；calibrated 必须有证据与时点
  7. param_key 拼键规则与 L0 ParamUsage 契约对齐（edge:/segment:/loop: 三种实测）
  8. 覆盖率统计：拓扑 material_input 边的参数覆盖缺口（信息项，不判 FAIL）

运行：venv\\Scripts\\python tests\\test_params_calibration.py（exit 0 = 全过）
"""
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "项目"))

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHAIN_DIR = os.path.join(ROOT, "项目", "L1", "chains")
PARAM_DIR = os.path.join(ROOT, "项目", "L1", "params")

results = []


def chk(name, fn):
    try:
        fn()
        results.append(("PASS", name))
    except Exception as e:
        results.append(("FAIL", f"{name}: {type(e).__name__}: {str(e)[:160]}"))


def load_chain(chain_id):
    with open(os.path.join(CHAIN_DIR, f"{chain_id}.yaml"), encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_params(chain_id):
    with open(os.path.join(PARAM_DIR, f"{chain_id}.yaml"), encoding="utf-8") as f:
        return yaml.safe_load(f)


def iter_params(prm):
    """跳过文件级元数据键，产出 (host, pname, spec)。覆盖 edges/segments/loops 三个 section。"""
    for section in ("edges", "segments", "loops"):
        for host, params in prm.get(section, {}).items():
            for pname, spec in params.items():
                yield host, pname, spec


def make_tests(chain_id):
    def t_parse():
        prm = load_params(chain_id)
        assert prm["chain_id"] == chain_id
        assert "edges" in prm or "segments" in prm
    yield f"[{chain_id}] YAML 可解析+chain_id 一致", t_parse

    def t_edge_keys():
        ch, prm = load_chain(chain_id), load_params(chain_id)
        topo_edges = {f"{e['from']}->{e['to']}" for e in ch["edges"]}
        bad = [k for k in prm.get("edges", {}) if k not in topo_edges]
        assert not bad, f"边键不在拓扑: {bad}"
    yield f"[{chain_id}] 边参数键与拓扑对齐", t_edge_keys

    def t_seg_keys():
        ch, prm = load_chain(chain_id), load_params(chain_id)
        topo_segs = {s["id"] for s in ch["segments"]}
        bad = [k for k in prm.get("segments", {}) if k not in topo_segs]
        assert not bad, f"环节键不在拓扑: {bad}"
    yield f"[{chain_id}] 环节参数键与拓扑对齐", t_seg_keys

    def t_loop_keys():
        from L0 import FeedbackType
        valid_loops = {t.value for t in FeedbackType}
        prm = load_params(chain_id)
        bad = [k for k in prm.get("loops", {}) if k not in valid_loops]
        assert not bad, f"loops 键与 L0 FeedbackType 不对齐: {bad}"
    yield f"[{chain_id}] 反馈环参数键与 L0 FeedbackType 对齐", t_loop_keys

    def t_five_fields():
        from L0 import ParamStatus
        valid_status = {s.value for s in ParamStatus}
        prm = load_params(chain_id)
        n = 0
        for host, pname, spec in iter_params(prm):
            for k in ("value", "status", "evidence_ids", "as_of", "caliber", "method"):
                assert k in spec, f"{host}.{pname} 缺 {k}"
            assert spec["status"] in valid_status, \
                f"{host}.{pname} status 非法: {spec['status']}（须为 L0 ParamStatus 值域）"
            n += 1
        assert n > 0, "未发现任何参数条目"
    yield f"[{chain_id}] 五件套齐备+status 与 L0 ParamStatus 对齐", t_five_fields

    def t_no_placeholder():
        prm = load_params(chain_id)
        for host, pname, spec in iter_params(prm):
            if spec["status"] == "uncalibrated":
                assert spec["value"] is None, \
                    f"{host}.{pname} 未校准却有数值——占位数违规（铁律：要么有证据要么 null）"
                assert spec["evidence_ids"] == [], \
                    f"{host}.{pname} 未校准却挂证据"
            elif spec["status"] == "calibrated":
                assert spec["value"] is not None, \
                    f"{host}.{pname} 已校准却无数值"
                assert spec["evidence_ids"], \
                    f"{host}.{pname} 已校准却无证据"
                assert spec["as_of"] is not None, \
                    f"{host}.{pname} 已校准却无时点"
    yield f"[{chain_id}] 铁律：要么有证据要么 null（无占位数）", t_no_placeholder

    def t_key_rule():
        from L0 import ParamUsage
        prm = load_params(chain_id)
        # 取第一条边参数实测拼键
        edges = prm.get("edges", {})
        if edges:
            host = next(iter(edges))
            pname = next(iter(edges[host]))
            key = f"edge:{host}.{pname}"
            ParamUsage(param_key=key, value=0.3, status="prior_uncalibrated",
                       evidence_ids=["E001"], as_of="2026-06-30")
        segs = prm.get("segments", {})
        if segs:
            host = next(iter(segs))
            pname = next(iter(segs[host]))
            key = f"segment:{host}.{pname}"
            ParamUsage(param_key=key, value=0.5, status="prior_uncalibrated",
                       evidence_ids=["E001"], as_of="2026-06-30")
        loops = prm.get("loops", {})
        if loops:
            host = next(iter(loops))
            pname = next(iter(loops[host]))
            key = f"loop:{host}.{pname}"
            ParamUsage(param_key=key, value=2.0, status="prior_uncalibrated",
                       evidence_ids=["E001"], as_of="2026-06-30")
    yield f"[{chain_id}] param_key 拼键规则与 ParamUsage 对齐（edge/segment/loop）", t_key_rule

    def t_coverage():
        ch, prm = load_chain(chain_id), load_params(chain_id)
        mi = {f"{e['from']}->{e['to']}" for e in ch["edges"] if e["relation"] == "material_input"}
        covered = set(prm.get("edges", {}))
        missing = mi - covered
        # 信息项：缺口只打印不判 FAIL（辅材边可按案例需要取舍）
        print(f"      信息: 物质流边 {len(mi)} 条，params 覆盖 {len(covered)}，缺口 {sorted(missing) if missing else '无'}")
    yield f"[{chain_id}] 覆盖率统计（信息项）", t_coverage


# 对 chains/ 下每个链自动找对应 params 文件跑校验
for fn in os.listdir(CHAIN_DIR):
    if fn.endswith(".yaml"):
        cid = fn[:-5]
        if os.path.exists(os.path.join(PARAM_DIR, f"{cid}.yaml")):
            for name, t in make_tests(cid):
                chk(name, t)
        else:
            print(f"信息: chains/{cid}.yaml 无对应 params/{cid}.yaml（允许，尚未建参数）")

fails = [n for s, n in results if s == "FAIL"]
for s, n in results:
    print(s, n)
print(f"TOTAL: {len(results)}  FAIL: {len(fails)}")
sys.exit(1 if fails else 0)

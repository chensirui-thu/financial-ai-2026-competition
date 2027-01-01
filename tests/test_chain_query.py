# -*- coding: utf-8 -*-
"""tests/test_chain_query.py — L2/chain_query 图谱查询工具测试

覆盖：
  A. 真实光伏拓扑（L1/pv.yaml）：加载 / 拓扑查询 / 可达 / 路径 / 别名 /
     反馈边 / 全量参数状态快照（29 条；状态随充入进度变化，断言结构纪律）
  B. mini fixture（tmp 自建 L1）：三态参数行为——
     get_param 三态可查、require_param 只拦无值 / 先验有值放行（2026-09-25
     修订：标记不拦路）、uncalibrated_on_paths 补缺条目、加载校验各失败分支
  C. 拼键规则：edge: / segment: / loop: 合法与非法键

运行：venv\\Scripts\\python tests\\test_chain_query.py（exit 0 = 全过）
"""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "项目"))

from L2.chain_query import (  # noqa: E402
    ChainQuery,
    ChainQueryError,
    UncalibratedParamError,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PV_L1 = os.path.join(ROOT, "项目", "L1")

results = []


def chk(name, fn):
    try:
        fn()
        results.append(("PASS", name))
    except Exception as e:
        results.append(("FAIL", f"{name}: {type(e).__name__}: {str(e)[:160]}"))


# ======================================================================
# A. 真实光伏拓扑
# ======================================================================

def a_load():
    cq = ChainQuery(PV_L1)
    assert cq.chain_ids == ["pv"]


def a_topology():
    cq = ChainQuery(PV_L1)
    seg = cq.get_segment("seg_polysilicon")
    assert seg.name == "多晶硅"
    assert "硅料" in seg.aliases
    # 上游：工业硅投入
    ups = {e.from_id for e in cq.upstream("seg_polysilicon")}
    assert ups == {"seg_industrialsilicon"}
    # 下游：硅片
    downs = {e.to_id for e in cq.downstream("seg_polysilicon")}
    assert downs == {"seg_wafer"}
    # 组件的上游应含 电池/玻璃/胶膜/背板/边框
    ups_mod = {e.from_id for e in cq.upstream("seg_module")}
    assert {"seg_cell", "seg_glass", "seg_encapsulant", "seg_backsheet", "seg_frame"} <= ups_mod


def a_reachable_paths():
    cq = ChainQuery(PV_L1)
    assert cq.reachable("seg_industrialsilicon", "seg_station")
    assert not cq.reachable("seg_station", "seg_industrialsilicon")  # 物料边单向
    paths = cq.material_paths("seg_industrialsilicon", "seg_station")
    assert paths, "主链路径枚举为空"
    main = ["seg_industrialsilicon", "seg_polysilicon", "seg_wafer",
            "seg_cell", "seg_module", "seg_station"]
    assert main in paths, f"六环节主链不在枚举结果中: {paths}"
    for p in paths:
        assert p[0] == "seg_industrialsilicon" and p[-1] == "seg_station"
        assert len(set(p)) == len(p)  # 简单路径无重复


def a_alias():
    cq = ChainQuery(PV_L1)
    assert cq.alias_resolve("硅料") == "seg_polysilicon"
    assert cq.alias_resolve("多晶硅") == "seg_polysilicon"
    assert cq.alias_resolve("不存在的东西") is None


def a_feedback_edges():
    cq = ChainQuery(PV_L1)
    fb = cq.feedback_edges()
    rels = {e.relation for e in fb}
    assert rels == {"demand_feedback", "capacity_response", "substitution_candidate"}


def a_params_state_snapshot():
    """真实 params 状态快照（条数固定；状态随充入进度变化——
    不断言"全未校准"，只断言结构纪律与状态值域）。"""
    cq = ChainQuery(PV_L1)
    recs = cq.all_params()
    # params 计数：edges 16（5×2+6×1）+ segments 7 + loops 6 + firms 3（企业层，
    # 2026-09-29 新增——资产负债率，支撑报告第 5 章财务稳健初判）= 32
    assert len(recs) == 32, f"参数条数 {len(recs)} != 32（params 改版请同步本测试）"
    valid = {"calibrated", "prior_uncalibrated", "uncalibrated"}
    assert all(r.status in valid for r in recs), "状态值域非法"
    # 铁律：uncalibrated ⇔ 无值（要么有值要么 null——无占位数）
    assert all((r.status == "uncalibrated") == (r.value is None) for r in recs)
    assert all(r.method for r in recs), "params 铁律：每条必须写 method 取数指引"
    # 企业层参数形态（firm: 拼键）——第五章消费
    firm_recs = [r for r in recs if r.param_key.startswith("firm:")]
    assert len(firm_recs) == 3, f"企业财务参数应 3 条（三家代表企业），得到 {len(firm_recs)}"
    assert all(r.param_key.endswith(".asset_liability_ratio") for r in firm_recs)


def a_require_rejects_no_value():
    """require_param 只拦无值参数（2026-09-25 修订：标记不拦路）。

    2026-09-26 改造：原实现依赖"真实 pv 里必存在无值条目"——数据全部
    充入后该前提失效（数据填满是项目目标，不是异常）。改为用 mini
    fixture 构造无值场景，测试从此与真实数据填充进度解耦。
    真实 pv 侧只验证"当前实际状态与断言一致"（全有值则全放行）。
    """
    tmp = make_mini_l1()
    try:
        # mini fixture 里 seg_a->seg_b.pass_through 是无值条目
        cq = ChainQuery(tmp)
        nv_key = "edge:seg_a->seg_b.pass_through"
        nv = cq.get_param(nv_key)
        assert nv is not None and nv.value is None and nv.status == "uncalibrated"
        try:
            cq.require_param(nv_key)
            raise AssertionError(f"无值参数 {nv_key} 竟然放行了")
        except UncalibratedParamError as e:
            assert "拒绝进入测算" in str(e)
            assert "method" in str(e) or "指引" in str(e)  # 报错带取数指引
        # 有值条目 → 放行（含 prior_uncalibrated——标记不拦路）
        rec_cal = cq.require_param("edge:seg_a->seg_b.cost_share")
        assert rec_cal.value == 0.42
        rec_prior = cq.require_param("edge:seg_b->seg_c.cost_share")
        assert rec_prior.value == 0.30 and rec_prior.status == "prior_uncalibrated"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # 真实 pv：当前状态一致性检查（不预设"必有无值条目"——
    # 数据填充进度变化不应导致测试失败）
    cq_pv = ChainQuery(PV_L1)
    for r in cq_pv.all_params():
        if r.value is None:
            try:
                cq_pv.require_param(r.param_key)
                raise AssertionError(f"无值参数 {r.param_key} 竟然放行了")
            except UncalibratedParamError:
                pass
        else:
            rec = cq_pv.require_param(r.param_key)
            assert rec.value == r.value


def a_uncalibrated_on_paths():
    cq = ChainQuery(PV_L1)
    paths = cq.material_paths("seg_polysilicon", "seg_station")
    miss = cq.uncalibrated_on_paths(paths)
    # 清单只含无值条目（有值的 calibrated/prior 不再计入）
    for k, r in miss:
        assert r.value is None, f"{k} 有值却被列入未校准清单"
    # 缺条目形式：辅材边（如玻璃→组件）无 pass_through 条目，也应被计入
    glass_paths = cq.material_paths("seg_glass", "seg_station")
    miss2 = cq.uncalibrated_on_paths(glass_paths)
    assert any(k == "edge:seg_glass->seg_module.pass_through" for k, _ in miss2)


# ======================================================================
# B. mini fixture：三态参数行为
# ======================================================================

MINI_CHAIN = """\
chain_id: mini
segments:
  - id: seg_a
    name: 甲环节
    aliases: [A环]
    position: upstream
  - id: seg_b
    name: 乙环节
    position: midstream
  - id: seg_c
    name: 丙环节
    position: downstream
edges:
  - from: seg_a
    to: seg_b
    relation: material_input
  - from: seg_b
    to: seg_c
    relation: material_input
  - from: seg_c
    to: seg_b
    relation: demand_feedback
  - from: seg_a
    to: seg_a
    relation: capacity_response
"""

MINI_PARAMS = """\
chain_id: mini
edges:
  seg_a->seg_b:
    cost_share:
      value: 0.42
      status: calibrated
      evidence_ids: [E001]
      as_of: "2026-06-30"
      caliber: 营业成本口径
      method: 测试用已校准条目
    pass_through:
      value: null
      status: uncalibrated
      evidence_ids: []
      as_of: null
      caliber: 价格传导口径
      method: 测试用未校准条目
  seg_b->seg_c:
    cost_share:
      value: 0.30
      status: prior_uncalibrated
      evidence_ids: []
      as_of: "2026-03-31"
      caliber: 营业成本口径
      method: 测试用先验条目
segments:
  seg_a:
    cr5:
      value: 0.87
      status: calibrated
      evidence_ids: [E002, E003]
      as_of: "2026-06-30"
      caliber: 名义产能口径
      method: 测试
loops:
  demand_backlash:
    trigger_price_rise_threshold:
      value: null
      status: uncalibrated
      evidence_ids: []
      as_of: null
      caliber: 涨幅基期口径
      method: 测试
"""


def make_mini_l1():
    tmp = tempfile.mkdtemp(prefix="l2_mini_l1_")
    os.makedirs(os.path.join(tmp, "chains"))
    os.makedirs(os.path.join(tmp, "params"))
    with open(os.path.join(tmp, "chains", "mini.yaml"), "w", encoding="utf-8") as f:
        f.write(MINI_CHAIN)
    with open(os.path.join(tmp, "params", "mini.yaml"), "w", encoding="utf-8") as f:
        f.write(MINI_PARAMS)
    return tmp


def b_three_states():
    tmp = make_mini_l1()
    try:
        cq = ChainQuery(tmp)
        # calibrated：get 与 require 都放行
        r1 = cq.require_param("edge:seg_a->seg_b.cost_share")
        assert r1.value == 0.42 and r1.status == "calibrated"
        # uncalibrated：get 可查，require 拒绝
        assert cq.get_param("edge:seg_a->seg_b.pass_through").status == "uncalibrated"
        try:
            cq.require_param("edge:seg_a->seg_b.pass_through")
            raise AssertionError("uncalibrated 放行了")
        except UncalibratedParamError:
            pass
        # prior_uncalibrated：有值 → require 放行（2026-09-25 修订：
        # 标记不拦路——先验/弱源可进测算，状态原样进快照供报告披露）
        r3 = cq.get_param("edge:seg_b->seg_c.cost_share")
        assert r3.value == 0.30 and r3.status == "prior_uncalibrated"
        r3r = cq.require_param("edge:seg_b->seg_c.cost_share")
        assert r3r.value == 0.30 and r3r.status == "prior_uncalibrated"
        # loop 键
        assert cq.get_param("loop:demand_backlash.trigger_price_rise_threshold") is not None
        # segment 键
        assert cq.require_param("segment:seg_a.cr5").value == 0.87
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def b_param_usage_snapshot():
    tmp = make_mini_l1()
    try:
        cq = ChainQuery(tmp)
        rec = cq.require_param("edge:seg_a->seg_b.cost_share")
        d = rec.to_param_usage()
        assert d["param_key"] == "edge:seg_a->seg_b.cost_share"
        assert d["value"] == 0.42
        assert d["evidence_ids"] == ["E001"]
        # uncalibrated 的 to_param_usage 应拒绝（无值可快照）
        rec2 = cq.get_param("edge:seg_a->seg_b.pass_through")
        try:
            rec2.to_param_usage()
            raise AssertionError("uncalibrated 竟然能出快照")
        except ChainQueryError:
            pass
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def b_missing_param():
    tmp = make_mini_l1()
    try:
        cq = ChainQuery(tmp)
        assert cq.get_param("edge:seg_b->seg_c.pass_through") is None  # 无条目
        try:
            cq.require_param("edge:seg_b->seg_c.pass_through")
            raise AssertionError("缺条目竟然放行")
        except ChainQueryError:
            pass
        # uncalibrated_on_paths 把缺条目计为未校准
        miss = cq.uncalibrated_on_paths([["seg_a", "seg_b", "seg_c"]])
        keys = [k for k, _ in miss]
        assert "edge:seg_b->seg_c.pass_through" in keys
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def b_bad_key_formats():
    tmp = make_mini_l1()
    try:
        cq = ChainQuery(tmp)
        for bad in ("seg_a.cost_share", "edge:seg_a->seg_b", "segment:seg_a",
                    "loop:unknown_type.x", "edge:seg_a->seg_B.cost_share"):
            try:
                cq.get_param(bad)
                raise AssertionError(f"非法键 {bad!r} 竟然没抛错")
            except ChainQueryError:
                pass
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def b_load_failures():
    tmp = make_mini_l1()
    try:
        # 1) 拓扑引用未定义环节
        with open(os.path.join(tmp, "chains", "bad1.yaml"), "w", encoding="utf-8") as f:
            f.write("chain_id: bad1\nsegments:\n  - id: seg_x\n    name: x\n    position: upstream\n"
                    "edges:\n  - from: seg_x\n    to: seg_ghost\n    relation: material_input\n")
        try:
            ChainQuery(tmp)
            raise AssertionError("幽灵环节没被拦住")
        except ChainQueryError:
            pass
        os.remove(os.path.join(tmp, "chains", "bad1.yaml"))

        # 2) uncalibrated 带占位值（在 loops 之前追加，保证仍是顶层 edges 的键）
        with open(os.path.join(tmp, "params", "mini.yaml"), encoding="utf-8") as f:
            src = f.read()
        src = src.replace(
            "loops:\n",
            "  seg_b->seg_c:\n    pass_through:\n      value: 0.5\n"
            "      status: uncalibrated\n      evidence_ids: []\n      as_of: null\n"
            "      caliber: 价格传导口径\n      method: x\n\nloops:\n",
            1,
        )
        with open(os.path.join(tmp, "params", "mini.yaml"), "w", encoding="utf-8") as f:
            f.write(src)
        try:
            ChainQuery(tmp)
            raise AssertionError("uncalibrated 占位值没被拦住")
        except ChainQueryError as e:
            assert "禁止占位数" in str(e)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ======================================================================
chk("[pv] 加载与 chain_ids", a_load)
chk("[pv] 拓扑查询（上下游/别名）", a_topology)
chk("[pv] 可达性与路径枚举", a_reachable_paths)
chk("[pv] 别名解析", a_alias)
chk("[pv] 三类反馈边", a_feedback_edges)
chk("[pv] 全量参数状态快照（29 条，结构纪律）", a_params_state_snapshot)
chk("[pv] require_param 只拦无值（含指引）", a_require_rejects_no_value)
chk("[pv] uncalibrated_on_paths 覆盖边与缺条目", a_uncalibrated_on_paths)
chk("[mini] 三态参数行为", b_three_states)
chk("[mini] ParamUsage 快照构造", b_param_usage_snapshot)
chk("[mini] 缺条目=未校准", b_missing_param)
chk("[mini] 非法拼键格式", b_bad_key_formats)
chk("[mini] 加载校验失败分支", b_load_failures)

fails = [n for s, n in results if s == "FAIL"]
for s, n in results:
    print(s, n)
print(f"TOTAL: {len(results)}  FAIL: {len(fails)}")
sys.exit(1 if fails else 0)

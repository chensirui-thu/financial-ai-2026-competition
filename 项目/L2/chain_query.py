"""L2/chain_query.py — 图谱查询工具（L2 数据层 · 你写两 Tool 之一）

《架构详解与提升版.md》§3.4 / §3.5 S2 的查询入口。一句话定位：
**只查询、不判断**——查拓扑（L1/chains）、查参数（L1/params），
参数无值时返回状态而非数值，参数状态的原样承运是本工具唯一"带语义"
的输出，"无数据拒绝计算"的报错点也在这里（缺陷③铁律的执行入口，
2026-09-25 修订：只拦无值，不拦弱源标记）。

依赖纪律：
- 只 import：标准库 / L0 契约 / yaml——禁止 skills、orchestrator、llm；
- 不做任何金融判断：哪个环节该受冲击、强度怎么打分，全是 L3 的活；
- 图校验规则（连通性等）与 tests/test_chains_topology.py 同源，
  若拓扑文件格式变更，两边同步改。

对外 API（Skill / 状态层消费）：
    ChainQuery(l1_root=...)                    # 加载全部 YAML 并做加载时校验
    cq.get_segment(seg_id) -> Segment
    cq.get_edge(from, to, relation=None) -> Edge | None
    cq.upstream(seg_id) / downstream(seg_id)   # 直接上下游（含边类型）
    cq.alias_resolve(name) -> seg_id | None    # 别名→环节 id（S0 归一化用）
    cq.reachable(from_id, to_id) -> bool       # material_input 可达性
    cq.material_paths(from_id, to_id) -> list  # 主链路径枚举（截断护环）
    cq.feedback_edges() -> list[Edge]          # 三类反馈边
    cq.get_param(param_key) -> ParamRecord | None
        param_key 拼键规则（与 L0 ParamUsage.param_key / params/pv.yaml 对齐）：
            "edge:<from>-><to>.<name>"     如 edge:seg_polysilicon->seg_wafer.cost_share
            "segment:<seg_id>.<name>"      如 segment:seg_polysilicon.cr5
            "loop:<type>.<name>"           如 loop:demand_backlash.trigger_price_rise_threshold
    cq.require_param(param_key) -> ParamRecord
        # S5 测算唯一合法取参入口：无值（value=null）抛 UncalibratedParamError
    cq.uncalibrated_on_paths(paths) -> list[tuple[str, ParamRecord]]
        # S2 参数完备性检查：路径涉及边的 cost_share/pass_through 未校准清单

ParamRecord 是 params YAML 五件套的冻结快照（value/status/evidence_ids/
as_of/caliber + method），供 L0 ParamUsage 直接构造参数快照。
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any

import yaml

from L0.enums import ParamStatus

__all__ = [
    "Segment",
    "Edge",
    "Company",
    "ParamRecord",
    "ChainQueryError",
    "UncalibratedParamError",
    "ChainQuery",
]

_PARAM_KEY_RE = re.compile(
    r"^(?:(?P<edge>edge:(?P<from>seg_[a-z0-9_]+)->(?P<to>seg_[a-z0-9_]+))"
    r"|(?P<segment>segment:(?P<seg>seg_[a-z0-9_]+))"
    r"|(?P<firm>firm:(?P<firm_id>firm_[a-z0-9_]+))"
    r"|(?P<loop>loop:(?P<loop_type>[a-z_]+)))"
    r"\.(?P<name>[A-Za-z0-9_]+)$"
)

#: 反馈边 relation → L0 FeedbackType 值的映射（loop: 拼键合法性由本表约束）
_FEEDBACK_RELATION_TO_LOOP: dict[str, str] = {
    "demand_feedback": "demand_backlash",
    "capacity_response": "supply_backlash",
    "substitution_candidate": "substitution_backlash",
}

#: 已知的"loop:" 键允许的 loop_type 值域（与 L0 FeedbackType 对齐）
_KNOWN_LOOP_TYPES = {
    "demand_backlash",
    "supply_backlash",
    "substitution_backlash",
}

#: require_param 允许放行的状态（2026-09-25 修订，用户拍板）：
#: calibrated / prior_uncalibrated 均放行——先验值（含 C 级研报来源）
#: 有值即可进测算，状态标记在报告与快照中如实透出（"标记不拦路"）；
#: 仅 uncalibrated（无值 / 缺条目）拒绝计算——闸门对准"没数据"，
#: 不再对准"数据来源弱"。理由：真实数据不足是常态，一刀切会让
#: 整条链无可测算路径；弱源可信度问题改由报告披露与置信度降档承担。
_REQUIRE_ALLOWED = {ParamStatus.CALIBRATED, ParamStatus.PRIOR_UNCALIBRATED}


class ChainQueryError(Exception):
    """chain_query 一切错误的基类（加载失败 / 键格式非法 / 引用不存在）。"""


class UncalibratedParamError(ChainQueryError):
    """缺陷③铁律的报错载体：require_param 撞上未校准参数。

    抛错信息必须包含 param_key / status / method——method 是 params YAML
    里"这个值该怎么校准"的指引，S2 生成 EvidenceRequest 时直接引用。
    """


@dataclass(frozen=True)
class Segment:
    seg_id: str
    name: str
    position: str
    aliases: tuple[str, ...] = ()
    pricing_mechanism: str | None = None
    notes: str | None = None


@dataclass(frozen=True)
class Edge:
    from_id: str
    to_id: str
    relation: str
    note: str | None = None


@dataclass(frozen=True)
class Company:
    """企业层条目（chains YAML 的 companies 段）：某企业对哪些环节有暴露。

    结构层只是"谁在哪经营"（零系数）；财务指标等数值在 params 的
    firms 子层（firm: 拼键）。S4 层级维消费：环节结论 → 企业方向性影响。
    """

    firm_id: str
    name: str
    exposure: tuple[str, ...] = ()
    notes: str | None = None


@dataclass(frozen=True)
class ParamRecord:
    """params YAML 五件套快照。value=None ⇔ status=uncalibrated 由加载校验保证。"""

    param_key: str
    value: float | None
    status: ParamStatus
    caliber: str
    method: str | None = None
    evidence_ids: tuple[str, ...] = ()
    as_of: Any | None = None

    def to_param_usage(self, override_value: float | None = None) -> dict:
        """构造 L0 ParamUsage 的输入 dict（date 由调用方转 date 对象）。"""
        value = self.value if override_value is None else override_value
        if value is None:
            raise ChainQueryError(
                f"{self.param_key} 无值可快照（status={self.status.value}），"
                "先校准或显式传 override_value"
            )
        return {
            "param_key": self.param_key,
            "value": value,
            "status": self.status,
            "evidence_ids": list(self.evidence_ids),
            "as_of": self.as_of,
        }


def _parse_param_key(param_key: str) -> dict:
    m = _PARAM_KEY_RE.match(param_key)
    if m is None:
        raise ChainQueryError(
            f"param_key 格式非法: {param_key!r}——合法拼键: "
            "'edge:<from>-><to>.<name>' / 'segment:<id>.<name>' / 'loop:<type>.<name>'"
        )
    return m.groupdict()


class ChainQuery:
    """L1 知识层的只读查询器。一个实例对应一个 L1 目录（可多产业链并存）。

    加载时校验（fail-fast，别等 S2 才发现图是破的）：
    1. chain_id 一致性：params/ 与 corpus 之外各文件 chain_id 对齐 chains/；
    2. 边引用闭合：所有 edges from/to 都在 segments 中；
    3. 边唯一性：   (from, to, relation) 不重复；
    4. 环节唯一性： seg id 不重复；
    5. params 边/环节键与拓扑对齐；loops 键与 L0 FeedbackType 值域对齐；
    6. 参数五件套齐备；status 值域合法；uncalibrated ⇔ value=null+证据空
       （calibrated ⇔ value≠null+证据非空+as_of 非空；prior_uncalibrated
       数值可用但证据可空、as_of 必填）。
    """

    def __init__(self, l1_root: str | os.PathLike[str]):
        self.l1_root = os.fspath(l1_root)
        self._chains: dict[str, dict] = {}
        self._params: dict[str, dict] = {}
        self._segments: dict[str, dict[str, Segment]] = {}
        self._companies: dict[str, dict[str, Company]] = {}
        self._edges: dict[str, list[Edge]] = {}
        self._adjacency: dict[str, dict[str, list[Edge]]] = {}
        self._alias_map: dict[str, dict[str, str]] = {}
        self._params_flat: dict[str, dict[str, ParamRecord]] = {}

        chains_dir = os.path.join(self.l1_root, "chains")
        params_dir = os.path.join(self.l1_root, "params")
        for d in (chains_dir, params_dir):
            if not os.path.isdir(d):
                raise ChainQueryError(f"L1 目录不存在: {d}")

        # ---------- 1. 加载 chains/*.yaml ----------
        for fn in sorted(os.listdir(chains_dir)):
            if not fn.endswith((".yaml", ".yml")):
                continue
            chain_id = os.path.splitext(fn)[0]
            with open(os.path.join(chains_dir, fn), encoding="utf-8") as f:
                data = yaml.safe_load(f)
            if not isinstance(data, dict) or "segments" not in data or "edges" not in data:
                raise ChainQueryError(f"{fn} 缺 segments/edges 顶层键")
            if data.get("chain_id") != chain_id:
                raise ChainQueryError(
                    f"{fn} chain_id({data.get('chain_id')!r}) 与文件名({chain_id!r})不一致"
                )
            self._chains[chain_id] = data

        if not self._chains:
            raise ChainQueryError(f"chains/ 目录下没有 YAML: {chains_dir}")

        # ---------- 2. 环节 / 邻接表 / 别名 ----------
        for cid, data in self._chains.items():
            segs: dict[str, Segment] = {}
            for s in data["segments"]:
                sid = s.get("id")
                if not isinstance(sid, str) or not sid:
                    raise ChainQueryError(f"[{cid}] 环节缺 id: {s!r}")
                if sid in segs:
                    raise ChainQueryError(f"[{cid}] 环节 id 重复: {sid}")
                segs[sid] = Segment(
                    seg_id=sid,
                    name=s.get("name", sid),
                    position=s.get("position", ""),
                    aliases=tuple(s.get("aliases") or ()),
                    pricing_mechanism=s.get("pricing_mechanism"),
                    notes=s.get("notes"),
                )
            self._segments[cid] = segs

            # ---- 企业层（可选段 companies）：结构校验与环节引用闭合 ----
            comps: dict[str, Company] = {}
            for c in (data.get("companies") or []):
                fid = c.get("id")
                if not isinstance(fid, str) or not fid:
                    raise ChainQueryError(f"[{cid}] 企业缺 id: {c!r}")
                if fid in comps:
                    raise ChainQueryError(f"[{cid}] 企业 id 重复: {fid}")
                exposure = tuple(c.get("exposure") or ())
                for sid in exposure:
                    if sid not in segs:
                        raise ChainQueryError(
                            f"[{cid}] 企业 {fid} 暴露环节未定义: {sid}")
                comps[fid] = Company(
                    firm_id=fid, name=c.get("name", fid),
                    exposure=exposure, notes=c.get("notes"),
                )
            self._companies[cid] = comps

            edges: list[Edge] = []
            edge_keys: set[tuple[str, str, str]] = set()
            for e in data["edges"]:
                for k in ("from", "to", "relation"):
                    if k not in e:
                        raise ChainQueryError(f"[{cid}] 边缺字段 {k}: {e!r}")
                if e["from"] not in segs or e["to"] not in segs:
                    raise ChainQueryError(
                        f"[{cid}] 边引用未定义环节: {e['from']}->{e['to']}"
                    )
                ek = (e["from"], e["to"], e["relation"])
                if ek in edge_keys:
                    raise ChainQueryError(f"[{cid}] 边重复: {ek}")
                edge_keys.add(ek)
                edges.append(
                    Edge(from_id=e["from"], to_id=e["to"],
                         relation=e["relation"], note=e.get("note"))
                )
            self._edges[cid] = edges

            adj: dict[str, list[Edge]] = {sid: [] for sid in segs}
            for e in edges:
                adj[e.from_id].append(e)
            self._adjacency[cid] = adj

            alias_map: dict[str, str] = {}
            for sid, seg in segs.items():
                alias_map[seg.name] = sid
                for a in seg.aliases:
                    alias_map[a] = sid
                alias_map[sid] = sid
            self._alias_map[cid] = alias_map

        # ---------- 3. 加载 params/*.yaml（可选） ----------
        for fn in sorted(os.listdir(params_dir)):
            if not fn.endswith((".yaml", ".yml")):
                continue
            chain_id = os.path.splitext(fn)[0]
            with open(os.path.join(params_dir, fn), encoding="utf-8") as f:
                data = yaml.safe_load(f)
            if chain_id not in self._chains:
                raise ChainQueryError(
                    f"params/{fn} 的 chain_id({chain_id}) 在 chains/ 中无对应拓扑"
                )
            if data.get("chain_id") != chain_id:
                raise ChainQueryError(
                    f"params/{fn} chain_id({data.get('chain_id')!r}) 与文件名不一致"
                )
            self._params[chain_id] = data

        # ---------- 4. 参数快照扁平化 + 五件套校验 ----------
        for cid, prm in self._params.items():
            flat: dict[str, ParamRecord] = {}
            topo_edges = {
                (e.from_id, e.to_id) for e in self._edges[cid]
            }
            for section, host_allowed in (
                ("edges", topo_edges),
                ("segments", set(self._segments[cid])),
                ("firms", set(self._companies[cid])),
            ):
                for host, params in (prm.get(section) or {}).items():
                    for pname, spec in params.items():
                        key = self._compose_param_key(section, host, pname)
                        flat[key] = self._build_param_record(key, spec)
                        # 拓扑对齐检查
                        if section == "edges":
                            from_id, to_id = host.split("->")
                            if (from_id, to_id) not in topo_edges:
                                raise ChainQueryError(
                                    f"参数键 {key!r} 引用了拓扑外边"
                                )
                        elif section == "segments":
                            if host not in host_allowed:
                                raise ChainQueryError(
                                    f"参数键 {key!r} 引用了拓扑外环节"
                                )
                        else:  # firms：企业须在 chains 的 companies 段
                            if host not in host_allowed:
                                raise ChainQueryError(
                                    f"参数键 {key!r} 引用了拓扑外企业"
                                    "（先在 chains/<chain>.yaml 的 companies 段定义）"
                                )
            for loop_type, params in (prm.get("loops") or {}).items():
                if loop_type not in _KNOWN_LOOP_TYPES:
                    raise ChainQueryError(
                        f"loops 键 {loop_type!r} 不在 L0 FeedbackType 值域内"
                    )
                for pname, spec in params.items():
                    key = f"loop:{loop_type}.{pname}"
                    flat[key] = self._build_param_record(key, spec)
            self._params_flat[cid] = flat

    # ------------------------------------------------------------------
    # 内部：param_key 拼接与五件套校验
    # ------------------------------------------------------------------
    @staticmethod
    def _compose_param_key(section: str, host: str, pname: str) -> str:
        if section == "edges":
            return f"edge:{host}.{pname}"
        if section == "segments":
            return f"segment:{host}.{pname}"
        if section == "firms":
            return f"firm:{host}.{pname}"
        raise ChainQueryError(f"未知 section: {section}")

    @staticmethod
    def _build_param_record(param_key: str, spec: Any) -> ParamRecord:
        if not isinstance(spec, dict):
            raise ChainQueryError(f"参数 {param_key} 五件套缺失（非 dict）: {spec!r}")
        for k in ("value", "status", "caliber"):
            if k not in spec:
                raise ChainQueryError(f"参数 {param_key} 缺五件套字段 {k}")
        try:
            status = ParamStatus(spec["status"])
        except ValueError as e:
            raise ChainQueryError(
                f"参数 {param_key} status 非法: {spec['status']!r}"
                f"（合法值: {[s.value for s in ParamStatus]}）"
            ) from e
        value = spec["value"]
        if value is not None and not isinstance(value, (int, float)):
            raise ChainQueryError(f"参数 {param_key} value 非数值: {value!r}")
        if isinstance(value, bool):
            raise ChainQueryError(f"参数 {param_key} value 不接受布尔值")
        evidence = tuple(spec.get("evidence_ids") or ())
        if any(not re.fullmatch(r"E[0-9]+", x) for x in evidence):
            raise ChainQueryError(f"参数 {param_key} evidence_ids 含非 E 前缀值")
        if status == ParamStatus.UNCALIBRATED:
            if value is not None:
                raise ChainQueryError(
                    f"参数 {param_key} uncalibrated 但 value={value!r}——"
                    "要么有证据，要么是 null，禁止占位数"
                )
            if evidence:
                raise ChainQueryError(
                    f"参数 {param_key} uncalibrated 但挂了证据 {evidence}——"
                    "有证据就该标 calibrated"
                )
        elif status == ParamStatus.CALIBRATED:
            if value is None or not evidence:
                raise ChainQueryError(
                    f"参数 {param_key} calibrated 必须有数值与证据"
                )
            if spec.get("as_of") is None:
                raise ChainQueryError(f"参数 {param_key} calibrated 必须有 as_of")
        # prior_uncalibrated：有数值、证据可空、as_of 必填
        elif spec.get("as_of") is None:
            raise ChainQueryError(
                f"参数 {param_key} prior_uncalibrated 必须有 as_of（先验时点）"
            )
        return ParamRecord(
            param_key=param_key,
            value=value,
            status=status,
            evidence_ids=evidence,
            as_of=spec.get("as_of"),
            caliber=spec["caliber"],
            method=spec.get("method"),
        )

    # ------------------------------------------------------------------
    # 基础元信息
    # ------------------------------------------------------------------
    @property
    def chain_ids(self) -> list[str]:
        return sorted(self._chains)

    def default_chain(self) -> str:
        """默认链：只有一条时直接返回，多条时报错要显式指定。"""
        if len(self._chains) == 1:
            return next(iter(self._chains))
        raise ChainQueryError(
            f"存在多条链 {self.chain_ids}，调用必须显式传 chain_id"
        )

    def _cid(self, chain_id: str | None) -> str:
        return chain_id if chain_id is not None else self.default_chain()

    # ------------------------------------------------------------------
    # 拓扑查询
    # ------------------------------------------------------------------
    def get_segment(self, seg_id: str, chain_id: str | None = None) -> Segment:
        cid = self._cid(chain_id)
        try:
            return self._segments[cid][seg_id]
        except KeyError:
            raise ChainQueryError(
                f"[{cid}] 环节不存在: {seg_id!r}（可用: {sorted(self._segments[cid])}）"
            ) from None

    def get_edge(
        self,
        from_id: str,
        to_id: str,
        relation: str | None = None,
        chain_id: str | None = None,
    ) -> Edge | None:
        """查一条边；relation=None 时返回任意类型的第一条命中。"""
        cid = self._cid(chain_id)
        for e in self._edges[cid]:
            if e.from_id == from_id and e.to_id == to_id:
                if relation is None or e.relation == relation:
                    return e
        return None

    def edges_of(self, chain_id: str | None = None) -> list[Edge]:
        return list(self._edges[self._cid(chain_id)])

    def upstream(self, seg_id: str, chain_id: str | None = None) -> list[Edge]:
        """谁向我投入（material_input 指向我的边）。

        只认物理投入：capacity_response 自环与 demand_feedback 回边不在此列
        （查反馈边用 feedback_edges()）。
        """
        cid = self._cid(chain_id)
        self.get_segment(seg_id, cid)
        return [
            e for e in self._edges[cid]
            if e.to_id == seg_id and e.relation == "material_input"
        ]

    def downstream(self, seg_id: str, chain_id: str | None = None) -> list[Edge]:
        """我向谁投入（从我出发的 material_input 边）。"""
        cid = self._cid(chain_id)
        self.get_segment(seg_id, cid)
        return [
            e for e in self._edges[cid]
            if e.from_id == seg_id and e.relation == "material_input"
        ]

    def alias_resolve(self, name: str, chain_id: str | None = None) -> str | None:
        """别名 → 环节 id。查不到返回 None（禁止抛错——S0 用它做软归一化）。"""
        return self._alias_map[self._cid(chain_id)].get(name)

    # ------------------------------------------------------------------
    # 企业层查询（S4 层级维消费）
    # ------------------------------------------------------------------
    def companies(self, chain_id: str | None = None) -> list[Company]:
        """全部企业条目（声明序）。"""
        return list(self._companies[self._cid(chain_id)].values())

    def get_company(self, firm_id: str, chain_id: str | None = None) -> Company:
        cid = self._cid(chain_id)
        try:
            return self._companies[cid][firm_id]
        except KeyError:
            raise ChainQueryError(
                f"[{cid}] 企业不存在: {firm_id!r}"
                f"（可用: {sorted(self._companies[cid])}）"
            ) from None

    def companies_exposed_to(
        self, seg_id: str, chain_id: str | None = None
    ) -> list[Company]:
        """对某环节有暴露的企业清单（按声明序）。"""
        self.get_segment(seg_id, chain_id)
        return [c for c in self.companies(chain_id) if seg_id in c.exposure]

    # ------------------------------------------------------------------
    # 图算法
    # ------------------------------------------------------------------
    def reachable(
        self, from_id: str, to_id: str, chain_id: str | None = None
    ) -> bool:
        """沿 material_input 边的可达性（BFS）。"""
        cid = self._cid(chain_id)
        self.get_segment(from_id, cid)
        self.get_segment(to_id, cid)
        if from_id == to_id:
            return True
        adj: dict[str, list[str]] = {}
        for e in self._edges[cid]:
            if e.relation == "material_input":
                adj.setdefault(e.from_id, []).append(e.to_id)
        seen, queue = {from_id}, [from_id]
        while queue:
            u = queue.pop(0)
            for v in adj.get(u, ()):
                if v == to_id:
                    return True
                if v not in seen:
                    seen.add(v)
                    queue.append(v)
        return False

    def material_paths(
        self,
        from_id: str,
        to_id: str,
        max_paths: int = 10,
        chain_id: str | None = None,
    ) -> list[list[str]]:
        """枚举 from→to 的 material_input 简单路径（DFS，按序截断）。

        供 S2 生成传导路径骨架、S4 展开 ConductionPath.path 用。
        max_paths 是安全阀：稀疏 BOM 图不会爆炸，但纪律上仍加截断。
        """
        cid = self._cid(chain_id)
        self.get_segment(from_id, cid)
        self.get_segment(to_id, cid)
        adj: dict[str, list[str]] = {}
        for e in self._edges[cid]:
            if e.relation == "material_input":
                adj.setdefault(e.from_id, []).append(e.to_id)

        results: list[list[str]] = []
        path: list[str] = []

        def dfs(node: str) -> None:
            if len(results) >= max_paths:
                return
            path.append(node)
            if node == to_id:
                results.append(list(path))
                path.pop()
                return
            for nxt in adj.get(node, ()):
                if nxt not in path:
                    dfs(nxt)
            path.pop()

        dfs(from_id)
        return results

    def feedback_edges(self, chain_id: str | None = None) -> list[Edge]:
        """三类反馈边（demand_feedback / capacity_response / substitution_candidate）。"""
        cid = self._cid(chain_id)
        return [
            e for e in self._edges[cid]
            if e.relation in _FEEDBACK_RELATION_TO_LOOP
        ]

    # ------------------------------------------------------------------
    # 参数查询
    # ------------------------------------------------------------------
    def get_param(
        self, param_key: str, chain_id: str | None = None
    ) -> ParamRecord | None:
        """查参数快照。键格式非法会抛错；查无此键返回 None（与 require_param 的
        根本差异：get_param 是"看一眼"，require_param 是"拿去算"）。"""
        groups = _parse_param_key(param_key)  # 格式非法即抛 ChainQueryError
        if groups.get("loop_type") is not None and groups["loop_type"] not in _KNOWN_LOOP_TYPES:
            raise ChainQueryError(
                f"loop_type {groups['loop_type']!r} 不在 L0 FeedbackType 值域"
            )
        return self._params_flat.get(self._cid(chain_id), {}).get(param_key)

    def require_param(
        self, param_key: str, chain_id: str | None = None
    ) -> ParamRecord:
        """S5 测算唯一合法取参入口：只拦"没数据"，不拦"来源弱"。

        （2026-09-25 修订，用户拍板：数据不足是常态，标记不拦路）
        - calibrated / prior_uncalibrated（有值）→ 返回快照；
          先验/弱源是**标记**，原样进 ParamUsage 快照，由报告如实披露；
        - 无值（uncalibrated，value=null）或缺条目 → UncalibratedParamError，
          报错信息带 method（params YAML 写明的取数指引），S2/S3 据此生成
          EvidenceRequest 去补数据。
        """
        rec = self.get_param(param_key, chain_id)
        if rec is None:
            raise ChainQueryError(
                f"参数不存在: {param_key!r}（先在 L1/params/<chain>.yaml 建五件套条目）"
            )
        if rec.status not in _REQUIRE_ALLOWED:
            raise UncalibratedParamError(
                f"参数 {param_key} 无值（status={rec.status.value}），拒绝进入测算——"
                f"取数指引: {rec.method or '（params 未写 method）'}"
            )
        return rec

    def uncalibrated_on_paths(
        self,
        paths: list[list[str]],
        param_names: tuple[str, ...] = ("cost_share", "pass_through"),
        chain_id: str | None = None,
    ) -> list[tuple[str, ParamRecord]]:
        """S2 参数完备性检查：路径上各边的指定参数未校准清单。

        返回 (param_key, ParamRecord) 列表，供 S2 逐条生成 EvidenceRequest。
        边上没有该参数条目也计入（缺条目 = 未校准的极端形式）。
        """
        cid = self._cid(chain_id)
        flat = self._params_flat.get(cid, {})
        out: list[tuple[str, ParamRecord]] = []
        for path in paths:
            for a, b in zip(path, path[1:]):
                for pname in param_names:
                    key = f"edge:{a}->{b}.{pname}"
                    rec = flat.get(key)
                    if rec is None:
                        out.append((
                            key,
                            ParamRecord(
                                param_key=key, value=None,
                                status=ParamStatus.UNCALIBRATED,
                                evidence_ids=(), as_of=None,
                                caliber="（条目缺失）", method=None,
                            ),
                        ))
                    elif rec.status not in _REQUIRE_ALLOWED:
                        out.append((key, rec))
        return out

    def all_params(self, chain_id: str | None = None) -> list[ParamRecord]:
        """全部参数快照（调试 / S2 全量完备性扫描用）。"""
        return list(self._params_flat.get(self._cid(chain_id), {}).values())

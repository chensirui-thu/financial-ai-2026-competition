"""L5/s3_evidence.py — S3 证据采集：ER 清单 → Evidence / DataGap

三段式：
  ① 确定性段：三个采集源全部走 deps["corpus"] 检索接口——
     a. ER 需求单（S2 生成的无值参数待采集清单）→ corpus.lookup(what)，
        未满足 → DataGap 如实声明（不静默丢弃）；
     b. 参数溯源（2026-09-28 新增）：S2 路径上各边的 cost_share /
        pass_through 参数的 evidence_ids 经 corpus.resolve(e_id) 解析入池——
        报告第 4 章参数条目的 [E***] 锚点由它支撑（台账接通前，参数证据
        不在本次运行证据集内，报告只能挂事件占位）；
     c. 事件来源入池：事件卡 source_ids 经 resolve 解析为真条目
        （语料无此号 → 留给 S7 兜底声明"待语料库补齐"）；
  ② 语言组织：LLM 综述证据与缺口；
  ③ 组装。

出口断言（说明书 fail-fast 铁律）：**evidences 为空 → 立即失败不进 S4**
（语料库一条都检索不到 = 上游配置问题，不是"数据少"——数据少走 DataGap）。

反方证据采集（2026-09-26 补实现，2026-09-28 接真实语料）：
- 对正向冲击构造三类反方质询模板（需求/供给/替代反噬——与 L1 拓扑三类
  反馈边同源），每条质询带两级探针（命中即止）：
    ① 结构化锚点 "key:<参数键子串>"——台账 used_for 结构化检索，最可靠
       （如 supply_backlash → 扩产时滞证据）；
    ② 中文短语文本回退——二字片段覆盖率打分（防误引阈值在语料层）；
- 检索命中 → 生成 CounterView（evidence_ids 非空是 L0 契约硬约束）；
- 全部探针零命中 → **不伪造**：counter_views 保持空，S6 如实记录
  "反方证据未采集"，报告第六章如实声明（"答不出就承认"同款纪律）。
  探针是启发式检索词、不绑定具体环节：换链后由语料命中与否决定，
  零命中即如实声明，不做案例硬编码。

E 号纪律（2026-09-28）：语料命中带 e_id 时**沿用语料库分配的号**
（台账 E001-E027），杜绝自编号与台账撞号（此前报告 "E016 不在证据清单"
的根源）；无 e_id 的语料（测试内存版）自编 E001 起、跳过池中已占号。
"""

from __future__ import annotations

from datetime import date, datetime

from L0.enums import ClaimType, Confidence
from L0.evidence import DataGap, Evidence
from L5.base import Context, StepError, StepResult

STEP = "S3"

#: 反方质询模板（三类反噬，与 L1 拓扑反馈边同源）。
#: 每条 = (质询角度, 结构化锚点, 文本回退短语)——检索命中才算采到反方证据。
#: 锚点用 L0 FeedbackType 值（架构层枚举，非案例数据）+ 参数键片段；
#: 文本短语是通用行业词（膨胀本链之外依然成立——换链后由语料命中决定）。
_COUNTER_QUERIES: tuple[tuple[str, str, str], ...] = (
    ("需求反噬：终端是否因涨价而萎缩（IRR 敏感/装机延迟）",
     "key:demand_backlash", "装机 需求 弹性"),
    ("供给反噬：涨价是否触发复产/扩产（供给回归）",
     "key:supply_backlash", "建设周期 爬坡"),
    ("替代反噬：涨价是否加速替代技术渗透",
     "key:substitution_backlash", "技术 路线 银耗"),
)

_DEF_AS_OF = date(2026, 6, 30)
_DEF_RETRIEVED = datetime(2026, 9, 16, 12, 0)


def card_source_check(ctx) -> bool:
    """事件卡自身带来源证据（source_ids 非空——L0 已强制，此处兜底复查）。"""
    card = ctx.event_card
    return bool(card is not None and card.source_ids)


def _as_date(v, default: date) -> date:
    if v is None:
        return default
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v))
    except ValueError:
        return default


def _as_datetime(v, default: datetime) -> datetime:
    if v is None:
        return default
    if isinstance(v, datetime):
        return v
    if isinstance(v, date):
        return datetime(v.year, v.month, v.day)
    try:
        return datetime.fromisoformat(str(v))
    except ValueError:
        return default


def _mk_evidence(eid: str, hit: dict) -> Evidence:
    """hit dict → L0 Evidence（缺省值安全兜底；内容字段不编造）。"""
    return Evidence(
        id=eid,
        source_type=hit.get("source_type", "B"),
        source_title=hit.get("source_title", "（未命名来源）"),
        locator=hit.get("locator", "unknown#0"),
        as_of=_as_date(hit.get("as_of"), _DEF_AS_OF),
        caliber=hit.get("caliber", "not_applicable"),
        quote=hit.get("quote"),
        url_or_path=hit.get("url_or_path"),
        retrieved_at=_as_datetime(hit.get("retrieved_at"), _DEF_RETRIEVED),
    )


class _Pool:
    """证据池：统一去重与 E 号分配（沿用语料号 / 自编避让已占号）。"""

    def __init__(self) -> None:
        self.items: list[Evidence] = []
        self.ids: set[str] = set()
        self._seq = 0

    def add_hit(self, hit: dict) -> str:
        eid = hit.get("e_id")
        if not eid:
            while True:
                self._seq += 1
                cand = f"E{self._seq:03d}"
                if cand not in self.ids:
                    eid = cand
                    break
        if eid in self.ids:
            return eid  # 已入池：复同号不重复添加
        self.ids.add(eid)
        self.items.append(_mk_evidence(eid, hit))
        return eid


def _collect_param_evidence(
    ctx: Context, deps: dict, corpus, pool: _Pool
) -> None:
    """参数溯源：路径边参数 + 企业财务参数的 evidence_ids 解析入池。

    走 L2 ChainQuery 读参数快照的 evidence_ids（台账号），再经 corpus.resolve
    取回来源字段。语料不支持按号解析（测试内存版）或缺多级信息时静默跳过
    ——参数证据是增强项，不阻塞管道（阻断/拒绝由 S5 把关）。

    企业财务参数（2026-09-29 新增）：firm:<id>.asset_liability_ratio 的
    证据（年报原句）也入池——报告第 5 章企业条目的锚点靠它支撑。
    """
    if not hasattr(corpus, "resolve"):
        return
    cq = deps.get("chain_query")
    if cq is None and deps.get("l1_root"):
        try:
            from L2.chain_query import ChainQuery
            cq = ChainQuery(deps["l1_root"])
        except Exception:  # noqa: BLE001 —— 溯源属增强，不阻塞采集
            return
    if cq is None:
        return
    chain_id = ctx.event_card.domain if ctx.event_card else None

    # 待溯源参数键集合：路径边参数 + 全部企业财务参数
    keys: list[str] = []
    seen_keys: set[str] = set()
    if ctx.located_paths:
        for path in ctx.located_paths:
            for a, b in zip(path, path[1:]):
                for pname in ("cost_share", "pass_through"):
                    key = f"edge:{a}->{b}.{pname}"
                    if key not in seen_keys:
                        seen_keys.add(key)
                        keys.append(key)
    try:
        for comp in cq.companies(chain_id=chain_id):
            key = f"firm:{comp.firm_id}.asset_liability_ratio"
            if key not in seen_keys:
                seen_keys.add(key)
                keys.append(key)
    except Exception:  # noqa: BLE001 —— 无企业段时静默跳过
        pass

    for key in keys:
        try:
            rec = cq.get_param(key, chain_id=chain_id)
        except Exception:  # noqa: BLE001
            continue
        if rec is None:
            continue
        for eid in rec.evidence_ids:
            if eid in pool.ids:
                continue
            hit = corpus.resolve(eid)
            if hit is not None:
                pool.add_hit(hit)


def _ensure_event_sources(ctx: Context, corpus, pool: _Pool) -> None:
    """事件来源入池：source_ids 逐个 resolve；解析不到 → 诚实占位声明。

    引用闭包纪律（L0 强制）：报告第 1 章事件陈述必引 source_ids，
    它们必须在最终 evidences 清单中——此处保证（真实条目优先；
    语料无此号时给带"未编入语料"字样的占位条目，不静默伪造来源）。
    """
    card = ctx.event_card
    if card is None:
        return
    for eid in card.source_ids:
        if eid in pool.ids:
            continue
        hit = corpus.resolve(eid) if hasattr(corpus, "resolve") else None
        if hit is not None:
            pool.add_hit(hit)
        else:
            pool.add_hit({
                "e_id": eid,
                "source_type": "B",
                "source_title": f"事件来源 {eid}（未编入语料——补齐后重跑）",
                "locator": "corpus_pending#0",
                "as_of": card.occurred_at,
                "caliber": "not_applicable",
                "quote": None,
                "retrieved_at": _DEF_RETRIEVED,
            })


def run(ctx: Context, llm, deps: dict) -> StepResult:
    requests = ctx.evidence_requests
    corpus = deps.get("corpus")
    if corpus is None:
        raise StepError(
            STEP, "deps['corpus'] 缺失——语料检索接口未注入（模块1 契约）")

    pool = _Pool()
    gaps: list[DataGap] = []

    # ---- a. ER 需求单采集 ----
    for req in requests:
        hit = corpus.lookup(req.what) if hasattr(corpus, "lookup") else None
        if hit is not None:
            eid = pool.add_hit(hit)
            req.filled_by = [eid]
        else:
            gaps.append(DataGap(
                id=f"GAP{len(gaps) + 1:03d}",
                request_id=req.id,
                impact="该系数未校准，S5 将拒绝计算相关路径（降级定性）",
                workaround="列入边界声明；后续语料补齐后重跑",
            ))

    # ---- b. 参数溯源证据 ----
    _collect_param_evidence(ctx, deps, corpus, pool)

    # ---- 出口断言（对真实采集结果；事件来源占位在其后加入，不参与本关）----
    # 两种合法通过：① 有新采证据；② 无需求单但上游已有证据（全校准场景）。
    # 真正非法：有需求单、语料一条都不命中、且上游也无证据（零证据禁进 S4）。
    if not pool.items and not ctx.evidences and requests:
        raise StepError(
            STEP,
            "evidences 为空：语料库对全部需求单零命中（检查 deps['corpus'] "
            "注入与语料冻结状态——零证据禁止进入 S4）",
            rollback_to=None)
    if not pool.items and not ctx.evidences and not requests \
            and not card_source_check(ctx):
        raise StepError(
            STEP, "既无需求单也无事件来源证据——输入链路断裂",
            rollback_to=None)

    # ---- c. 事件来源入池（闭包保障：第 1 章事件陈述的 [E***] 必在清单内）----
    _ensure_event_sources(ctx, corpus, pool)

    # ---- 反方证据采集（强制项：说明书 §1.2 S3）----
    # 两级探针：结构化锚点（key: 前缀，台账 used_for 检索）→ 文本回退。
    # 命中才生成 CounterView（L0 契约要求 evidence_ids 非空——无证据的
    # 反方观点不成立）。零命中不伪造，S6 如实记录、报告如实声明。
    from L0.claim import CounterView
    counter_views: list = []
    for idx, (angle, anchor, text) in enumerate(_COUNTER_QUERIES, start=1):
        hit = None
        if hasattr(corpus, "lookup"):
            hit = corpus.lookup(anchor)
            if hit is None:
                hit = corpus.lookup(text)
        if hit is None:
            continue
        eid = pool.add_hit(hit)
        counter_views.append(CounterView(
            claim_id=f"CL{idx:03d}",   # 骨架期占位关联；正式版挂到对应正向 Claim
            view=angle,
            evidence_ids=[eid],
            disposition="open",        # 采集到 ≠ 已处理：默认并列展示（不选边）
        ))

    # 主证据 + 反方证据一并进上下文（按 id 合并去重——回退重跑不重复）；
    # 缺口清单同步落袋（勿删——S7 第八章与 S6 数据缺口核对消费）
    _merged: dict[str, Evidence] = {e.id: e for e in ctx.evidences}
    for _e in pool.items:
        _merged[_e.id] = _e
    ctx.evidences = list(_merged.values())
    ctx.data_gaps = gaps
    ctx.counter_views = counter_views

    # ---- ② 语言组织 ----
    narrative = ""
    try:
        out = llm.complete("s3_narrative", ctx={"evidence": {
            "n_filled": len(pool.items),
            "n_gaps": len(gaps),
            "gap_impacts": [g.impact for g in gaps[:5]],
        }})
        narrative = out.get("narrative", "")
    except Exception:
        narrative = (f"证据采集：命中 {len(pool.items)} 条，"
                     f"缺口 {len(gaps)} 条已如实登记")

    # ---- ③ 组装 ----
    ev_ids = tuple(e.id for e in pool.items)
    return StepResult(
        step=STEP, ok=True,
        data={"filled": len(pool.items), "gaps": len(gaps),
              "counter_views": len(counter_views)},
        narrative=narrative,
        evidence_ids=ev_ids or tuple(ctx.event_card.source_ids),
        claim_type=ClaimType.FACT,        # 证据本身是既成事实
        confidence=Confidence.LOW if gaps else Confidence.MID,
        warnings=(f"数据缺口 {len(gaps)} 项",) if gaps else (),
    )

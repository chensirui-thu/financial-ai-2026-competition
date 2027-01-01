"""L5/s4_conduction.py — S4 传导推演（骨架级：方向维 + 阻断标记 + 反馈环结构）

完整版三维展开（方向×时间×层级）是决赛目标；MVP 骨架实现：
  ① 确定性段：
     a. 对 S2 枚举的每条路径生成 ConductionPath（level=segment，
        horizon=short——骨架默认短期；direction=cost_push——成本推动）；
     b. 阻断点：路径上第一条**无值**（uncalibrated，value=null）的
        pass_through 边标记 is_blocked（缺数据的诚实降级：转嫁率未知
        = 阻断待定）。**先验值（prior_uncalibrated）不阻断**——
        2026-09-25 起"标记不拦路"：有值即可推演，来源偏弱由报告披露；
     c. 反馈环：从 ChainQuery 读反馈边结构，产出 FeedbackLoop 骨架
        （未校准 → quantified=False + confidence 降档，与 L3 判据一致）；
  ② 语言组织：LLM 组织推演叙述（保留分时间层表述的约束在提示词里）；
  ③ 组装：全部标 INFERENCE。

案例无关：环节 id 全部来自 ctx.located_paths / ChainQuery，零字面量。
"""

from __future__ import annotations

from L0.enums import (
    AnalysisLevel,
    ClaimType,
    Confidence,
    Direction,
    FeedbackType,
    Horizon,
    ImpactSign,
    Intensity,
    ShockType,
)
from L0.conduction import ConductionPath, FeedbackLoop
from L5.base import Context, StepError, StepResult

STEP = "S4"

#: ChainQuery 反馈边 relation → L0 FeedbackType（与 L2 私有映射一致；
#: 这里显式重声明避免跨层 import L2 内部符号）
_REL_TO_LOOP = {
    "demand_feedback": FeedbackType.DEMAND_BACKLASH,
    "capacity_response": FeedbackType.SUPPLY_BACKLASH,
    "substitution_candidate": FeedbackType.SUBSTITUTION_BACKLASH,
}

#: 净影响方向 → 中文（报告第 5 章素材）
_SIGN_ZH = {
    ImpactSign.POSITIVE: "利好",
    ImpactSign.NEGATIVE: "利空",
    ImpactSign.MIXED: "分化",
    ImpactSign.UNCERTAIN: "不确定",
}

#: 反馈环机理说明（定性命中，2026-09-30 用户反馈"不能只画俩箭头"）——
#: 三类环各自的**经济机理**文案：为什么这个环会自我瓦解、通过什么路径、
#: 观察什么信号。与 L3/feedback_loop.py 的判据清单同源（那份是"打分条件"，
#: 这份是"给人读的机理叙述"），声明式外置——评审可逐条审阅话术。
_LOOP_MECHANISM: dict[FeedbackType, str] = {
    FeedbackType.DEMAND_BACKLASH: (
        "机理：上游涨价沿链条传导至组件后，终端电站的收益率（IRR）被压低；"
        "当收益率跌破投资底线，装机需求会推迟或取消，反向压缩上游出货——"
        "原本支撑涨价的『需求稳定』假设被涨价本身破坏。"
        "观察信号：终端 IRR 水平、装机招标节奏、项目储备的延期比例。"
    ),
    FeedbackType.SUPPLY_BACKLASH: (
        "机理：涨价抬升环节毛利率，一旦超过扩产触发线，存量产能复产、"
        "新增产能开工；由于扩产存在建设时滞（决策到投产通常需数月到一年），"
        "供给在涨价后集中释放，把价格重新压回——高利润自我招致供给。"
        "观察信号：行业毛利率水位、开工率与复产公告、在建产能投产时间表。"
    ),
    FeedbackType.SUBSTITUTION_BACKLASH: (
        "机理：涨价的环节若存在替代技术或替代材料（如背板被第二块玻璃替代），"
        "价格上升会加快替代路线的经济性交叉，客户切换后需求结构被永久改写——"
        "涨价在短期内获利，代价是长期需求池缩小。"
        "观察信号：替代路线成本曲线、渗透率提升速度、下游技术切换公告。"
    ),
}

#: 环路类型的落点说明（该环在产业链上"卡"在哪两个环节之间）
_LOOP_ANCHOR_NOTE: dict[FeedbackType, str] = {
    FeedbackType.DEMAND_BACKLASH: "结构落点：终端需求侧（下游→上游的反向压缩）",
    FeedbackType.SUPPLY_BACKLASH: "结构落点：供给侧自环（本环节产能对自身的反噬）",
    FeedbackType.SUBSTITUTION_BACKLASH: "结构落点：替代关系两侧（被替代方→替代方）",
}


def _segment_signs(paths_out: list, sv=None) -> dict[str, ImpactSign]:
    """环节 → 企业视角的方向（该环节企业"受益/受损"）。

    语义（2026-09-29 修正，与用户纠查"减产为什么利空"同源）：
    - **震中环节**：取冲击的 direction（对目标环节的利好/利空）——
      反内卷/减产 → 震中企业受益（利好）；扩产/跌价 → 震中企业受损；
    - **其余环节**：取路径 sign（作为下游的成本承压/改善方向）。
    L0 的 ConductionPath.sign 是"路径末端受影响方向"，把它直接用在
    震中企业上会得出"减产对硅料企业利空"的反向结论——此处按环节角色
    取值，两者语义不同不可混用。
    """
    signs: dict[str, set[ImpactSign]] = {}
    for cp in paths_out:
        for seg in cp.path:
            signs.setdefault(seg, set()).add(cp.sign)
    out: dict[str, ImpactSign] = {}
    target = getattr(sv, "target_segment", None) if sv is not None else None
    for seg, s in signs.items():
        if seg == target and sv is not None and sv.direction in (1, -1):
            out[seg] = (ImpactSign.POSITIVE if sv.direction == 1
                        else ImpactSign.NEGATIVE)
        else:
            out[seg] = next(iter(s)) if len(s) == 1 else ImpactSign.UNCERTAIN
    return out


def _build_firm_impacts(
    ctx: Context, cq, paths_out: list, thresholds: dict | None = None
) -> tuple[list[dict], list[str]]:
    """企业层影响：环节方向 × 企业暴露 → 方向性影响 + 财务稳健初判。

    数据来源（全部案例无关，结构性读取）：
    - 企业清单与暴露：cq.companies()（L1 chains 的 companies 段）
    - 环节方向：本步产出的路径 sign（_segment_signs）
    - 财务指标：firm:<id>.asset_liability_ratio（L1 params 的 firms 子层，
      台账校准——无值则如实标注"未评"）
    - 财务稳健分档：L3 firm_heterogeneity.financial_endurance（单指标版）

    输出 dict 列表（进 Context.firm_impacts → S7 第 5 章）：
        firm_id / firm_name / exposure / net_sign / net_sign_zh /
        alr / endurance / endurance_zh / hedge_note / evidence_ids
    """
    from L3 import firm_heterogeneity as fh_skill

    warnings: list[str] = []
    sv0 = ctx.shock_vectors[0] if ctx.shock_vectors else None
    signs = _segment_signs(paths_out, sv0)
    impacts: list[dict] = []

    for comp in cq.companies():
        covered = [s for s in comp.exposure if s in signs]
        if not covered:
            # 暴露环节未被本次传导覆盖 → 该企业不在本次冲击范围内（跳过）
            continue
        # 净方向：多环节按 1/1 计数（无营收占比时的等权近似——如实进
        # hedge_note；有营收拆分的完整版在决赛层级维）
        vals = []
        for s in covered:
            sg = signs[s]
            vals.append(1 if sg == ImpactSign.POSITIVE
                        else (-1 if sg == ImpactSign.NEGATIVE else 0))
        total = sum(vals)
        if total > 0:
            net = ImpactSign.POSITIVE
        elif total < 0:
            net = ImpactSign.NEGATIVE
        else:
            net = ImpactSign.UNCERTAIN

        ev_ids: list[str] = []
        alr = None
        endurance_zh = "未评（缺财务数据）"
        try:
            rec = cq.get_param(f"firm:{comp.firm_id}.asset_liability_ratio")
        except Exception:  # noqa: BLE001 —— 无此参数不算错（企业未充数据）
            rec = None
        if rec is not None and rec.value is not None:
            alr = rec.value
            ev_ids.extend(rec.evidence_ids)
            # 财务稳健分档（单指标：资产负债率；权重自动归一）
            th = thresholds
            if th is None and getattr(cq, "l1_root", None):
                try:
                    from L3._base import load_thresholds
                    th = load_thresholds(cq.l1_root)
                except Exception:  # noqa: BLE001
                    th = None
            if th:
                try:
                    sr = fh_skill.financial_endurance(
                        cash_to_debt=None, asset_liability_ratio=alr,
                        ocf_to_debt=None, thresholds=th,
                        mvp_two_indicator=True)
                    grade = sr.result["grade"]
                    endurance_zh = {"strong": "稳健", "mid": "中性",
                                    "weak": "偏弱"}[grade]
                except Exception:  # noqa: BLE001 —— 打分缺配置时如实标注
                    endurance_zh = "未评（评分配置缺失）"
        else:
            warnings.append(
                f"企业 {comp.name} 缺财务参数（firm:{comp.firm_id}."
                "asset_liability_ratio）——财务稳健如实标未评")

        hedge_note = None
        if len(comp.exposure) > 1:
            hedge_note = (f"一体化布局（{'、'.join(comp.exposure)}）："
                          "内部传导≠市场传导，净影响为多环节等权近似")
        impacts.append({
            "firm_id": comp.firm_id, "firm_name": comp.name,
            "exposure": list(comp.exposure),
            "net_sign": net.value, "net_sign_zh": _SIGN_ZH[net],
            "alr": alr, "endurance_zh": endurance_zh,
            "hedge_note": hedge_note, "evidence_ids": ev_ids,
        })
    return impacts, warnings


def run(ctx: Context, llm, deps: dict) -> StepResult:
    if not ctx.located_paths:
        raise StepError(STEP, "上游缺定位路径（S2 未执行？）", rollback_to="S2")
    cq = deps.get("chain_query")
    if cq is None and deps.get("l1_root"):
        # 与 S2/S5 同款兜底：deps 未显式注入时从 l1_root 自建
        # （2026-09-26 修复：此前 S4 漏了兜底 → 反馈环静默为 0，
        #  拓扑明明有 3 类反馈边却一个环都生不出来）
        from L2.chain_query import ChainQuery
        cq = ChainQuery(deps["l1_root"])
    card = ctx.event_card
    ev_ids = tuple(e.id for e in ctx.evidences) or tuple(card.source_ids)

    paths_out: list[ConductionPath] = []
    blocked: list[str] = []
    cp_seq = 0

    uncalibrated_keys = {k for k, _ in ctx.uncalibrated_params}

    # 路径 sign 推导（2026-09-28，替代硬编码 NEGATIVE——用户纠查
    # "减产为什么对价格利空"的第三处落点）：
    # 冲击对震中环节的方向 → 沿链传导后对下游的影响方向。
    #   量/价冲击：震中受利好（供给收缩/涨价 → 环节价格上行）→
    #              下游采购成本抬升承压（NEGATIVE）；反之改善（POSITIVE）。
    #   成本冲击：方向映射相反——成本上行对震中利空（direction=-1），
    #              但环节售价将上调 → 下游承压（NEGATIVE）；成本下行为
    #              利好（direction=+1）→ 下游改善（POSITIVE）。
    # 冲击方向未判定 → 如实标 UNCERTAIN（禁止默认值）。
    sv0 = ctx.shock_vectors[0] if ctx.shock_vectors else None
    if sv0 is None:
        path_sign = ImpactSign.UNCERTAIN
        sign_basis = "无冲击向量：路径影响方向如实标不确定（禁止默认值）"
    elif sv0.shock_type == ShockType.COST:
        if sv0.direction == -1:
            path_sign = ImpactSign.NEGATIVE
            sign_basis = "成本上行（震中承压）→ 环节售价上调 → 下游采购成本抬升"
        else:
            path_sign = ImpactSign.POSITIVE
            sign_basis = "成本下行（震中受益）→ 环节售价可降 → 下游成本改善"
    elif sv0.direction == 1:
        path_sign = ImpactSign.NEGATIVE
        sign_basis = "成本推动：震中环节受利好（价格上行）→ 下游采购成本抬升承压"
    else:
        path_sign = ImpactSign.POSITIVE
        sign_basis = "成本改善：震中环节受利空（价格下行）→ 下游采购成本减轻"

    for path in ctx.located_paths:
        if len(path) < 2:
            continue  # 单环节无传导
        cp_seq += 1
        # 阻断判定（2026-09-25 修订）：路径上任一边的 pass_through **无值**
        # → 本路径阻断待定；先验值（prior_uncalibrated）有值即放行
        # （"标记不拦路"——来源偏弱不再阻断推演，由报告披露）。
        blocked_here = any(
            f"edge:{a}->{b}.pass_through" in uncalibrated_keys
            for a, b in zip(path, path[1:])
        )
        cp = ConductionPath(
            id=f"CP{cp_seq:03d}",
            shock_id=ctx.shock_vectors[0].id if ctx.shock_vectors else "SH001",
            path=list(path),
            direction=Direction.COST_PUSH,
            horizon=Horizon.SHORT,
            level=AnalysisLevel.SEGMENT,
            sign=path_sign,                    # 由冲击方向推导（非硬编码）
            intensity=Intensity.MID,
            intensity_basis=(f"{sign_basis}；强度依据：骨架级默认档"
                             "（MVP：参数未校准不给高分贝结论）"),
            is_blocked=blocked_here,
            block_reason=(
                "转嫁率无值（未校准）：传导强度无法量化，标记阻断待定"
                "（S5 将拒绝该路径测算）") if blocked_here else None,
            # 证据锚点纪律（2026-09-29 用户纠查"引用滥挂成灾"）：
            # 传导路径由拓扑结构推演（无独立语料证据）——不再把全量证据
            # 清单挂在每条路径上（"人人有份"=人人没有）；溯源走 S7 的
            # method_ref（S4:CPxxx），真需要时由 S7 从路径边参数解析。
            evidence_ids=[],
        )
        paths_out.append(cp)
        if blocked_here:
            blocked.append(cp.id)

    ctx.conduction_paths = paths_out
    ctx.block_points = blocked

    # ---- 反馈环骨架：从拓扑反馈边生成 ----
    loops_out: list[FeedbackLoop] = []
    loop_warnings: list[str] = []
    if cq is None:
        # 显式警告而非静默跳过（2026-09-26）：cq 缺失时反馈环归零是
        # 结构性缺失，必须让 trace 与报告看得见（防"静默空结果"）
        loop_warnings.append(
            "ChainQuery 未注入且无 l1_root 兜底：反馈环未能从拓扑生成"
            "（本应为 3 类反馈边的骨架环）")
    else:
        fb_edges = cq.feedback_edges(chain_id=card.domain)
        fb_seq = 0
        for e in fb_edges:
            fb_seq += 1
            ltype = _REL_TO_LOOP[e.relation]
            # 触发条件（2026-09-30 用户反馈"不能只画俩箭头"）：
            # 此前是套话式占位"环参数未校准：触发条件待 S3 补证后评估"，
            # 读者看不出这个环在说什么。现在写**定性机理 + 观察信号**
            # （文案声明式外置于 _LOOP_MECHANISM，与 L3 判据清单同源）；
            # 参数未校准的纪律照旧如实声明（定量仍不给，定性给足）。
            loops_out.append(FeedbackLoop(
                id=f"FB{fb_seq:03d}",
                loop_type=ltype,
                path=[e.from_id, e.to_id, e.from_id],  # 首尾闭合（L0 校验要求）
                trigger_condition=(
                    f"{_LOOP_ANCHOR_NOTE[ltype]}；"
                    f"{_LOOP_MECHANISM[ltype]}"
                    "触发阈值参数尚未校准：定量触发时点不给，"
                    "仅作定性提示（待 S3 补证与 params 校准后转定量）"),
                time_lag=Horizon.MID,
                strength=Intensity.LOW,
                self_dissolving=False,        # 强度 low：骨架期不判自我瓦解
                # 证据锚点纪律（2026-09-29）：环结构由拓扑反馈边推演——
                # 不再挂全量清单（此前"替代反噬环"挂着"银耗"E002 的根源）
                evidence_ids=[],
            ))
        if not fb_edges:
            loop_warnings.append(
                f"链 {card.domain} 拓扑中无反馈边——反馈环为空"
                "（拓扑缺失或该链未定义反馈关系）")
    ctx.feedback_loops = loops_out

    # ---- 企业层（层级维）：环节结论 → 代表企业方向性影响 + 财务稳健初判 ----
    # 2026-09-29 新增（用户纠查"第 5 章整章空转"）：选题3 明写"对企业经营
    # 和盈利的影响"是必答项。实现路径：
    #   ① 企业清单与环节暴露来自 chains 的 companies 段（案例数据，零硬编码）；
    #   ② 环节方向取该环节在传导路径上的 sign（路径末端之外的中间环节：
    #      取含该环节的路径 sign；无路径覆盖 → 不确定）；
    #   ③ 财务稳健：L3 firm_heterogeneity.financial_endurance 打分
    #      （输入为台账校准的资产负债率——firm: 键参数）；
    #   ④ 一体化对冲：多环节暴露的企业在此如实标注（内部传导≠市场传导）。
    firm_impacts: list[dict] = []
    firm_warnings: list[str] = []
    if cq is not None:
        firm_impacts, firm_warnings = _build_firm_impacts(
            ctx, cq, paths_out, thresholds=deps.get("thresholds"))
    else:
        firm_warnings.append(
            "ChainQuery 缺失：企业层影响未评估（层级维需拓扑企业段）")
    ctx.firm_impacts = firm_impacts

    # ---- ② 语言组织 ----
    narrative = ""
    try:
        out = llm.complete("s4_narrative", ctx={"conduction": {
            "n_paths": len(paths_out),
            "n_blocked": len(blocked),
            "n_loops": len(loops_out),
            "loop_types": [l.loop_type.value for l in loops_out],
        }})
        narrative = out.get("narrative", "")
    except Exception:
        narrative = (
            f"传导推演（骨架）：{len(paths_out)} 条路径，"
            f"阻断待定 {len(blocked)} 条，反馈环 {len(loops_out)} 个"
        )

    # ---- ③ 组装 ----
    warns: list[str] = []
    if blocked:
        warns.append(f"阻断待定路径 {len(blocked)} 条（转嫁率未校准）")
    warns.extend(loop_warnings)
    warns.extend(firm_warnings)
    return StepResult(
        step=STEP, ok=True,
        data={"paths": len(paths_out), "blocked": blocked,
              "loops": len(loops_out), "firms": len(firm_impacts)},
        narrative=narrative,
        evidence_ids=ev_ids,
        claim_type=ClaimType.INFERENCE,
        confidence=Confidence.LOW,   # 骨架级 + 参数未校准：低置信是诚实值
        warnings=tuple(warns),
    )

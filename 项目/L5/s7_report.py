"""L5/s7_report.py — S7 报告生成：组装八章 Report + ReportBundle

三段式：
  ① 确定性段：把 Context 各步产物组装成结构化数据骨架（八章框架、
     三标/证据引用）——**并准备"研报素材包"**（各步产出的实质内容，
     用中文展示名表达，供 LLM 撰写章节正文）；
  ② 语言组织：LLM 按研报笔法撰写核心结论 + 各章正文（s7_summary /
     s7_chapter_*），数值全部照抄素材包、不得改写；
  ③ 组装：LLM 叙述进各章首条 Claim，结构化明细条目随后（证据锚点
     按机器值保留）——LLM 挂掉时用确定性兜底文本（仍可读，不空白）。

设计要点（2026-09-26 大改，用户反馈"报告要像研报"）：
- **展示层/机器层分离**：正文写中文名（多晶硅→硅片），结构化字段
  （evidence_ids / param_key / id）保持机器值不变（可追溯性不受损）；
- **LLM 参与面扩大**：从"只写结论段"扩到"八章正文"——这是研报感的
  来源；素材包给足实采内容（路径/环/数值/参数），LLM 只做语言组织；
- **数字格式化**：委托 display.fmt_*，杜绝浮点噪声与裸露小数。

出口断言（L0 契约即执法）：Report/ReportBundle 构造本身会校验
八章不重不漏、证据引用闭包、event_id 一致——构造失败 = 出口断言
失败，fail-fast（pydantic ValidationError 转 StepError）。
"""

from __future__ import annotations

from datetime import datetime

from L0.enums import ClaimType, Confidence, ImpactSign
from L0.claim import Claim
from L0.report import CHAPTER_TITLES, Chapter, Report, ReportBundle
from L2.chain_query import ChainQuery
from L5.base import Context, StepError, StepResult
from L5.display import (
    DisplayNamer, fmt_certainty_short, fmt_num, fmt_param_value, fmt_range,
    fmt_status_short,
)

STEP = "S7"


def _mk_claim(seq: int, text: str, step: str, ev: list[str],
              ctype=ClaimType.INFERENCE, conf=Confidence.MID,
              method_ref: str | None = None) -> Claim:
    return Claim(id=f"CL{seq:03d}", text=text, claim_type=ctype,
                 evidence_ids=ev, step=step, confidence=conf,
                 method_ref=method_ref)


def _make_namer(ctx: Context, deps: dict) -> DisplayNamer:
    """构造展示名解析器（ChainQuery 缺失时优雅降级为原值）。"""
    cq = deps.get("chain_query")
    if cq is None and deps.get("l1_root"):
        try:
            cq = ChainQuery(deps["l1_root"])
        except Exception:  # noqa: BLE001 —— 展示层降级不阻塞报告
            cq = None
    return DisplayNamer(cq)


def _build_material(ctx: Context, card, namer: DisplayNamer,
                    refusal_detail: str) -> dict:
    """研报素材包（中文表达，供 LLM 撰写各章正文）。

    键名纪律（2026-09-28 修正）：传导路径一律进 "conduction"（含未阻断的
    全部路径）；真实阻断点单独进 "blocked_points"。此前全部路径挂在
    "blocked" 键下，误导 LLM 写出"传导受阻"——与实际 is_blocked=False、
    S4/S5 零警告的事实矛盾（"键名即语义"，素材键不得名不副实）。

    企业素材（2026-09-29 新增）：firms 键承载 S4 层级维产出的企业影响
    （方向 + 财务稳健初判 + 证据号）——第 5 章（选题3 明写的必答项）
    不再整章空转。
    """
    m: dict = {
        "event": {
            "title": card.title, "type": card.event_type,
            "certainty": card.certainty.zh, "scope": card.scope,
            "occurred": card.occurred_at.isoformat(),
        },
        "shock": "不可量化（无可挂证据的量化依据）",
        "paths": [], "conduction": [], "blocked_points": [], "loops": [],
        "quant": [], "refusals": refusal_detail or "无",
        "counters": [cv.view for cv in ctx.counter_views],
        "failed": list(ctx.failed_checks),
        "firms": [],
        "n_evidences": len(ctx.evidences), "n_gaps": len(ctx.data_gaps),
        "target": namer.seg(ctx.run_meta.get("target_segment", "")) or "（未定位）",
    }
    if ctx.shock_vectors:
        sv = ctx.shock_vectors[0]
        # 方向语义消歧（2026-09-28）：direction 是"对震中环节的利好/利空"，
        # 不是价格涨跌——只写"方向利空"会误导读者以为价格要跌。
        m["shock"] = (
            f"{sv.shock_type.zh}，幅度 "
            f"{fmt_range(sv.magnitude_low, sv.magnitude_high, sv.magnitude_unit)}，"
            f"对{namer.seg(sv.target_segment)}环节"
            f"{'利好' if sv.direction == 1 else '利空'}（方向语义：对目标环节的"
            "影响，非价格涨跌），"
            f"置信度{sv.confidence.zh}")
    for i, p in enumerate(ctx.located_paths[:5], start=1):
        m["paths"].append(f"路径{i}：{namer.chain(p)}")
    for cp in ctx.conduction_paths[:5]:
        m["conduction"].append(
            f"{namer.chain(cp.path)}｜方向{cp.direction.zh}｜"
            f"时间层{cp.horizon.zh}｜强度{cp.intensity.zh}")
        if cp.is_blocked:
            m["blocked_points"].append(f"{namer.chain(cp.path)}：{cp.block_reason}")
    for lo in ctx.feedback_loops[:5]:
        # 环素材含机理说明（2026-09-30 用户反馈"不能只画俩箭头"）——
        # LLM 撰写第 3 章时能引用环的机理与观察信号，而不是复述箭头串
        m["loops"].append(
            f"{lo.loop_type.zh}环（路径：{namer.chain(lo.path)}）｜"
            f"强度{lo.strength.zh}｜"
            + ("可能自我瓦解" if lo.self_dissolving else "暂不足以瓦解主结论")
            + f"｜{lo.trigger_condition}")
    for qr in ctx.quant_results:
        params = "；".join(
            f"{namer.param(pu.param_key)}={fmt_param_value(pu.param_key, pu.value)}"
            f"（{fmt_status_short(pu.status)}）" for pu in qr.params_used)
        m["quant"].append(
            f"{namer.seg(qr.target)}：{qr.metric} "
            f"{fmt_range(qr.result_low, qr.result_high, qr.result_unit)}"
            f"（{qr.method.zh}）｜参数：{params}")
    for fi in ctx.firm_impacts:
        m["firms"].append(_fmt_firm(fi, namer))
    return m


def _fmt_firm(fi, namer: DisplayNamer) -> str:
    """企业影响 → 素材行（中文表达；fi 为 dict，字段见 S4 产出约定）。"""
    segs = "、".join(namer.seg(s) for s in fi.get("exposure", ()))
    parts = [
        f"{fi.get('firm_name', fi.get('firm_id', '（未命名）'))}"
        f"（暴露环节：{segs or '未声明'}）",
        f"净影响方向：{fi.get('net_sign_zh', '不确定')}",
    ]
    if fi.get("alr") is not None:
        parts.append(f"资产负债率 {fmt_num(fi['alr'] * 100, 2)}%"
                     f"（{fi.get('endurance_zh', '未评')}）")
    if fi.get("hedge_note"):
        parts.append(fi["hedge_note"])
    if fi.get("evidence_ids"):
        parts.append("证据：" + " ".join(f"[{e}]" for e in fi["evidence_ids"]))
    return "｜".join(parts)


_FALLBACKS: dict[int, str] = {
    1: "",
    2: "本事件冲击的核心环节及其在下游的传导链条如下（逐条列出）。",
    3: "按成本推动方向展开三维传导，并识别反馈环与阻断点。",
    4: "对具备数据条件的环节进行敏感性测算，数值与参数如实列示。",
    5: "企业级影响评估：代表企业按环节结论给方向性影响与财务稳健初判。",
    6: "对主结论的反方质询并列展示，不选边，供决策者结合分歧裁断。",
    7: "结论适用边界与置信度说明如下。",
    8: "证据与本运行的数据缺口如实列示。",
}

#: 第 5 章无企业数据时的兜底（如实声明，不编造企业结论）
_FALLBACKS_NO_FIRM = (
    "企业级影响评估：本次运行未纳入企业层数据（L1 chains 的 companies "
    "段与 params 的 firms 子层未配置或与本链无交集）——如实声明，"
    "相关判断待企业数据补齐。")

#: 各章素材切片（2026-09-29 用户纠查"同一段话印两遍"）：
#: 此前每章都拿全量素材 dict(mat)，LLM 只能互为复读；现在按章只给
#: 本章增量的键（+ 事件背景），提示词要求"只写本章增量、不重复他章"。
_CHAPTER_KEYS: dict[int, tuple[str, ...]] = {
    2: ("event", "shock", "target", "paths"),
    3: ("event", "shock", "target", "conduction", "blocked_points", "loops"),
    4: ("event", "shock", "quant", "refusals"),
    5: ("event", "shock", "firms"),
    6: ("event", "counters"),
    7: ("event", "shock", "failed", "refusals", "n_gaps"),
    8: ("event", "n_evidences", "n_gaps", "failed"),
}


def _material_for_chapter(mat: dict, no: int) -> dict:
    """素材按章切片：只给本章需要的键（防跨章复读）。

    每章都带上 event（背景必需）与 chapter_no/title（提示词定位），
    其余键按 _CHAPTER_KEYS 白名单过滤——LLM 拿不到他章素材，
    结构上不可能写出他章内容的改写版。
    """
    keys = _CHAPTER_KEYS.get(no, ("event",))
    payload = {k: mat[k] for k in keys if k in mat}
    payload["chapter_no"] = no
    payload["chapter_title"] = CHAPTER_TITLES[no]
    return payload


def _llm_text(llm, prompt_name: str, ctx_key: str, payload: dict,
              fallback: str) -> str:
    """取一句 LLM 叙述（失败静默降级为确定性兜底——LLM 挂了报告仍可读）。"""
    try:
        out = llm.complete(prompt_name, ctx={ctx_key: payload})
        text = (out.get("narrative") or "").strip()
        return text or fallback
    except Exception:  # noqa: BLE001 —— 叙述属增强，不阻塞结构产出
        return fallback


def run(ctx: Context, llm, deps: dict) -> StepResult:
    card = ctx.event_card
    if card is None:
        raise StepError(STEP, "上游缺事件卡", rollback_to="S0")
    ev_all = [e.id for e in ctx.evidences] or list(card.source_ids)
    generated_at: datetime = deps.get("generated_at") or datetime(2026, 9, 16, 12, 0)
    namer = _make_namer(ctx, deps)
    seq = 0

    def next_seq() -> int:
        nonlocal seq
        seq += 1
        return seq

    # 证据锚点纪律（2026-09-29 用户纠查"引用滥挂成灾"）：
    # 每条论断只挂**它自己的**证据——此处只保留事件来源（第 1 章事件陈述
    # 与 S0 的既有引用）；其余章节的兜底一律作废：挂不上宁可空着
    # （L6 只对 fact 类强制要求证据；inference 靠 method_ref 可追溯）。
    # 完整清单在附录总表（附表四）——"人人有份"等于"人人没有"。
    ev_event = list(card.source_ids)
    _ev_set = set(ev_all)

    def dedup_ev(ids) -> list[str]:
        """去重保序 + 只保留在本次证据清单内的号（引用闭包纪律）。"""
        seen: dict[str, None] = {}
        for e in (ids or ()):
            if e in _ev_set:
                seen[e] = None
        return list(seen)

    # 拒绝数按类型陈述（2026-09-26）："参数无值"与"值域越界"不同源
    _kinds: dict[str, int] = {}
    for r in ctx.quant_refusals:
        k = r.get("kind", "其他") if isinstance(r, dict) else "其他"
        _kinds[k] = _kinds.get(k, 0) + 1
    refusal_detail = "；".join(f"{k} {v} 条" for k, v in sorted(_kinds.items()))

    # ---- 素材包（中文表达；LLM 与兜底文本共用同一套事实）----
    mat = _build_material(ctx, card, namer, refusal_detail)

    # ---- ② 语言组织（结论段 + 八章正文；素材按章切片防复读）----
    conclusion = _llm_text(llm, "s7_summary", "summary", mat, "")
    if not conclusion:
        conclusion = _fallback_conclusion(ctx, card, refusal_detail, namer)

    fb5 = (_FALLBACKS[5] if ctx.firm_impacts else _FALLBACKS_NO_FIRM)
    chapter_narr: dict[int, str] = {}
    for no in range(1, 9):
        if no == 1:
            chapter_narr[1] = ""      # 第 1 章不再复述结论（去重：结论独占封面）
            continue
        payload = _material_for_chapter(mat, no)
        chapter_narr[no] = _llm_text(
            llm, f"s7_ch{no}", "material", payload,
            fb5 if no == 5 else _FALLBACKS[no])

    # ---- ① 确定性组装：八章 ----
    tgt_zh = mat["target"]

    def ch_claim(ch_no: int, ev: list[str], ctype=ClaimType.INFERENCE,
                 conf=Confidence.MID, method: str | None = None) -> Claim:
        return _mk_claim(next_seq(), chapter_narr[ch_no], f"S{max(ch_no - 1, 0)}"
                         if ch_no > 1 else "S7", ev, ctype=ctype, conf=conf, method_ref=method)

    # 第 2 章明细：路径（中文链条）
    # 锚点纪律（2026-09-29 用户纠查"引用滥挂成灾"）：每条论断只挂它自己的
    # 证据——震中定位由事件触发（挂事件来源）；路径枚举是拓扑结构推演
    # （无独立证据，挂空 + method_ref 可溯源），不再兜底全量清单。
    ch2_extra = [_mk_claim(next_seq(), f"震中环节：{tgt_zh}", "S2", ev_event,
                           method_ref="S2:event_locate")]
    for i, p in enumerate(ctx.located_paths[:5], start=1):
        ch2_extra.append(_mk_claim(
            next_seq(), f"传导路径{i}：{namer.chain(p)}", "S2", [],
            method_ref="L2:material_paths"))

    # 第 3 章明细：传导与环
    # （2026-09-30 用户反馈"不能只画俩箭头，至少定性用文字解释"）：
    # 路径条目加"传导机制"（方向→代价：谁涨谁承压）；
    # 环条目加"机理说明 + 观察信号"（取自 S4 写入的 trigger_condition，
    # 文案声明式外置于 _LOOP_MECHANISM，与 L3 判据清单同源）。
    ch3_extra = []
    for cp in ctx.conduction_paths[:5]:
        blk = f"；阻断待定（{cp.block_reason}）" if cp.is_blocked else ""
        head = namer.chain(cp.path)
        target_zh = namer.seg(cp.path[0])
        tail_seg = namer.seg(cp.path[-1])
        # 传导机制一句话（区分"链条两端的相反影响"——上游受益/下游承压
        # 是同一枚硬币的两面，说清楚才不会被读成矛盾）
        if cp.sign == ImpactSign.NEGATIVE:
            mech = (f"传导机制：{cp.direction.zh}路径——{target_zh}的价格变动"
                    f"沿投入关系逐级顺价，链条下游（终点 {tail_seg}）的"
                    "采购成本相应抬升、毛利承压；即上游环节受益、"
                    "下游环节承压，两端方向相反但相互对应")
        elif cp.sign == ImpactSign.POSITIVE:
            mech = (f"传导机制：{cp.direction.zh}路径——{target_zh}的价格变动"
                    f"沿投入关系逐级传导，链条下游（终点 {tail_seg}）的"
                    "采购成本相应减轻、毛利改善；即上游让利、"
                    "下游成本改善，两端方向相反但相互对应")
        else:
            mech = (f"传导机制：{cp.direction.zh}路径——影响方向因冲击性质"
                    "未完全判定，如实标注不确定")
        ch3_extra.append(_mk_claim(
            next_seq(),
            f"{head}｜方向维：{cp.direction.zh}｜时间维：{cp.horizon.zh}"
            f"｜层级维：{cp.level.zh}｜强度：{cp.intensity.zh}{blk}。{mech}",
            "S4", dedup_ev(cp.evidence_ids),
            method_ref=f"S4:{cp.id}"))
    for lo in ctx.feedback_loops[:5]:
        # trigger_condition 已含"结构落点 + 机理 + 观察信号 + 校准声明"
        # （S4 写入）；渲染层原样透出——不再只给箭头串。
        # 括号纪律（2026-09-30）：外层用"｜"分隔而非括号——horizon.zh
        # 等字段自带括号（"中期（3-18月）"），套外层即嵌套。
        status = ("可能自我瓦解" if lo.self_dissolving
                  else f"强度{lo.strength.zh}，暂不足以瓦解主结论")
        ch3_extra.append(_mk_claim(
            next_seq(),
            f"{lo.loop_type.zh}环｜路径：{namer.chain(lo.path)}｜"
            f"时滞档位：{lo.time_lag.zh}｜判断：{status}。{lo.trigger_condition}",
            "S4", dedup_ev(lo.evidence_ids), method_ref=f"S4:{lo.id}"))

    # 第 4 章明细：测算（中文参数名 + 格式化数值）
    # 引用闭包纪律（L0 强制）：Claim 引用的 E-id 必须在 bundle.evidences
    # 清单内——参数快照里的证据（来自 L1/params 台账）可能不在本次运行
    # 采集的证据集里，此时**不再回退事件来源**（2026-09-29：宁可空着，
    # 也不让参数条目挂无关证据）；无溯源的参数条目如实标"·无证据溯源"。
    ch4_extra = []
    for qr in ctx.quant_results:
        ch4_extra.append(_mk_claim(
            next_seq(),
            f"{namer.seg(qr.target)}：{qr.metric} "
            f"{fmt_range(qr.result_low, qr.result_high, qr.result_unit)}"
            f"（{qr.method.zh}）",
            "S5", dedup_ev(qr.evidence_ids),
            method_ref=f"skill:pass_through/{qr.id}"))
        for pu in qr.params_used:
            # 参数锚点纪律（2026-09-28）：只挂该参数自己的溯源证据
            # （L1/params 的 evidence_ids，经 S3 解析入清单）——无溯源时
            # 不得拿事件来源充数（此前 1.15 先验值错挂 [E026] 的根源：
            # 参数明明无证据，报告却指向无关来源）。
            pu_ev = dedup_ev(pu.evidence_ids)
            # 文案去嵌套（2026-09-30 用户反馈"（先验值（未校准）·无证据溯源）"）：
            # 状态短名 + 溯源标注用"｜"分隔，单层括号
            _status = fmt_status_short(pu.status)
            _src_note = "" if pu_ev else "｜无证据溯源"
            ch4_extra.append(_mk_claim(
                next_seq(),
                f"参数 {namer.param(pu.param_key)} = "
                f"{fmt_param_value(pu.param_key, pu.value)}"
                f"（{_status}{_src_note}）",
                "S5", pu_ev,
                ctype=ClaimType.FACT if pu_ev else ClaimType.INFERENCE,
                method_ref="L1:params"))
    if ctx.quant_refusals:
        # 拒绝原因分类陈述（2026-09-28 扩充）："数据不足"与"类型未接线"
        # 是两类问题（前者补数据、后者补能力），混称会误导排查方向
        _has_unwired = any(
            (r.get("kind") == "类型未接线") for r in ctx.quant_refusals
            if isinstance(r, dict))
        _tail = ("——数据不足不硬算" if not _has_unwired
                 else "——其中类型未接线为模型能力边界（不把量当价算），"
                      "其余为数据/参数问题")
        ch4_extra.append(_mk_claim(
            next_seq(), f"拒绝计算 {len(ctx.quant_refusals)} 条"
            f"（{refusal_detail}）{_tail}", "S5", ev_event))

    # 第 5 章明细：企业影响（P0-4，2026-09-29）——选题3 必答项
    # 每条企业一行：净方向 + 财务稳健初判 + 一体化标注；锚点挂企业财务
    # 参数的溯源证据（年报原句），挂不上则空 + method_ref 可溯源。
    ch5_extra = []
    for fi in ctx.firm_impacts:
        exp_zh = "、".join(namer.seg(s) for s in fi.get("exposure", ()))
        parts = [f"{fi['firm_name']}（暴露环节：{exp_zh}）",
                 f"净影响方向：{fi.get('net_sign_zh', '不确定')}"]
        if fi.get("alr") is not None:
            parts.append(
                f"资产负债率 {fmt_num(fi['alr'] * 100, 2)}%"
                f"，财务稳健度：{fi.get('endurance_zh', '未评')}")
        else:
            parts.append("财务稳健度：未评（缺年报财务数据）")
        if fi.get("hedge_note"):
            # hedge_note 内部含机器 id——展示层替换为中文名
            note = fi["hedge_note"]
            for sid in fi.get("exposure", ()):
                note = note.replace(sid, namer.seg(sid))
            parts.append(note)
        ch5_extra.append(_mk_claim(
            next_seq(), "；".join(parts), "S4",
            dedup_ev(fi.get("evidence_ids") or ()),
            method_ref=f"S4:firm_impact/{fi.get('firm_id', '?')}"))
    if not ch5_extra:
        ch5_extra.append(_mk_claim(
            next_seq(),
            "本次运行未生成企业级条目（L1 拓扑企业段为空，或企业暴露环节"
            "未被本次传导覆盖）——如实声明，具体企业影响待数据补齐",
            "S4", [], method_ref="S4:firm_impacts_empty"))

    chapters = [
        Chapter(no=1, title=CHAPTER_TITLES[1], claims=[
            # 去重（2026-09-29）：结论段已独占封面"核心结论"块——
            # 第 1 章只留事件陈述（fact），不再复述结论全文（此前同页印两遍）
            _mk_claim(next_seq(),
                      f"事件：{card.title}（{card.event_type}，"
                      f"{fmt_certainty_short(card.certainty)}）",
                      "S0", list(card.source_ids), ctype=ClaimType.FACT),
        ]),
        Chapter(no=2, title=CHAPTER_TITLES[2],
                claims=[ch_claim(2, ev_event)] + ch2_extra),
        Chapter(no=3, title=CHAPTER_TITLES[3],
                claims=[ch_claim(3, ev_event)] + (ch3_extra or [
                    _mk_claim(next_seq(), "无传导路径产出", "S4", [],
                              method_ref="S4:empty")])),
        Chapter(no=4, title=CHAPTER_TITLES[4],
                claims=[ch_claim(4, ev_event)] + ch4_extra),
        Chapter(no=5, title=CHAPTER_TITLES[5],
                claims=[ch_claim(5, ev_event)] + ch5_extra),
        Chapter(no=6, title=CHAPTER_TITLES[6],
                claims=[ch_claim(6, dedup_ev(
                    cv.evidence_ids[0] for cv in ctx.counter_views))],
                counter_views=list(ctx.counter_views)),
        Chapter(no=7, title=CHAPTER_TITLES[7], claims=[
            ch_claim(7, ev_event, conf=Confidence.LOW),
            _mk_claim(next_seq(),
                      f"时效：事件确定性为{card.certainty.zh}"
                      + ("，即无强制力——结论在'自愿执行'假设下成立"
                         if card.certainty.value == "announced" else ""),
                      "S7", ev_event, conf=Confidence.LOW),
            # 文案专业化（2026-09-30 用户反馈"像系统日志"）：
            # "校验状态：未通过 0 项（全部通过）" → 人话表述；未通过时
            # 逐项列明（仍如实，不粉饰）
            _mk_claim(next_seq(),
                      ("本章结论已通过全部内部校验（逻辑闭环、反方吸收、"
                       "口径一致、参数完备、类比一致、数据自洽）。"
                       if not ctx.failed_checks else
                       f"本章结论有 {len(ctx.failed_checks)} 项内部校验"
                       "未通过，已在文末逐项声明——相关判断请结合该声明使用。"),
                      "S7", ev_event, conf=Confidence.LOW),
        ]),
        Chapter(no=8, title=CHAPTER_TITLES[8], claims=[
            ch_claim(8, ev_event, ctype=ClaimType.FACT),
            _mk_claim(next_seq(),
                      f"证据 {len(ctx.evidences)} 条（清单见附表）；"
                      f"数据缺口 {len(ctx.data_gaps)} 项"
                      + ("（明细见缺口条目）" if ctx.data_gaps else "（无缺口）"),
                      "S3", ev_event, ctype=ClaimType.FACT),
        ]),
    ]

    try:
        report = Report(
            event_id=card.id,
            title=f"产业链影响分析报告：{card.title}",
            overall_conclusion=(conclusion or "（结论段生成失败）")[:800],
            chapters=chapters,
            generated_at=generated_at,
        )
        bundle = ReportBundle(
            report=report,
            event_card=card,
            shock_vectors=ctx.shock_vectors,
            evidences=ctx.evidences or _fallback_evidences(card),
            conduction=_build_conduction_matrix(ctx),
            quant_results=ctx.quant_results,
            failed_checks=ctx.failed_checks,
            trace_file=deps.get("trace_path", "trace.jsonl"),
        )
    except Exception as e:  # pydantic ValidationError → 出口断言失败
        raise StepError(STEP, f"报告契约校验失败: {e}") from e

    ctx.report = report
    ctx.report_bundle = bundle

    return StepResult(
        step=STEP, ok=True, data=bundle,
        narrative=conclusion,
        evidence_ids=tuple(ev_all),
        claim_type=ClaimType.INFERENCE,
        confidence=Confidence.LOW if ctx.failed_checks else Confidence.MID,
        warnings=tuple(ctx.failed_checks),
    )


def _build_conduction_matrix(ctx: Context) -> list:
    """组装传导矩阵容器（2026-09-30 修复"conduction 恒空"）。

    此前 ReportBundle.conduction 硬编码空列表——模块4 的图表/视频
    没有数据源（第 2 章叫"图谱视图"却无图可画，用户 P2-11 指出）。
    现在把 S4 产出的路径与反馈环按冲击分组组装成 ConductionMatrix。

    纪律：
    - 契约要求 paths 非空（min_length=1）——无路径时不造空矩阵，
      返回空列表（渲染层如实跳过，不伪造图）；
    - block_points 与 is_blocked 双写一致（L0 v1.1 校验会拦不一致）；
    - 零业务判断：只是把 Context 已有结构重新分组，不新增结论。
    """
    from L0.conduction import ConductionMatrix

    if not ctx.conduction_paths:
        return []
    shock_id = (ctx.shock_vectors[0].id if ctx.shock_vectors else "SH001")
    # 当前单冲击（SH001）：全部路径/环归入同一矩阵。
    # 多冲击场景（决赛扩展）按 shock_id 分组即可——此处按 id 分桶已就绪。
    by_shock: dict[str, dict] = {}
    for cp in ctx.conduction_paths:
        bucket = by_shock.setdefault(cp.shock_id, {"paths": [], "loops": []})
        bucket["paths"].append(cp)
    for lo in ctx.feedback_loops:
        # 反馈环无自身 shock_id 字段——归入本次主冲击（单冲击语义）
        by_shock.setdefault(shock_id, {"paths": [], "loops": []})
        by_shock[shock_id]["loops"].append(lo)

    out = []
    for sid, b in by_shock.items():
        if not b["paths"]:
            continue  # 契约：paths 非空
        out.append(ConductionMatrix(
            shock_id=sid,
            paths=b["paths"],
            loops=b["loops"],
            block_points=[p.id for p in b["paths"] if p.is_blocked],
        ))
    return out


def _fallback_conclusion(ctx: Context, card, refusal_detail: str,
                         namer: DisplayNamer) -> str:
    """兜底核心结论（LLM 不可用时）——研报笔法、中文名、格式化数字。"""
    parts: list[str] = [f"事件「{card.title}」（{card.certainty.zh}）。"]

    if ctx.shock_vectors:
        sv = ctx.shock_vectors[0]
        parts.append(
            f"冲击量化显示，{sv.shock_type.zh}幅度约 "
            f"{fmt_range(sv.magnitude_low, sv.magnitude_high, sv.magnitude_unit)}，"
            f"对{namer.seg(sv.target_segment)}环节"
            f"{'利好' if sv.direction == 1 else '利空'}，"
            f"置信度{sv.confidence.zh}。")
    else:
        parts.append("冲击幅度因缺乏可挂证据的量化依据，已如实声明为不可量化。")

    tgt = namer.seg(ctx.run_meta.get("target_segment", "")) or "（未定位）"
    if ctx.located_paths:
        chain = namer.chain(ctx.located_paths[0])
        parts.append(
            f"冲击自{tgt}向产业链下游传导（{chain}）"
            + (f"，其中 {len(ctx.block_points)} 条路径存在阻断待定"
               if ctx.block_points else "，当前无阻断点")
            + f"；识别反馈环 {len(ctx.feedback_loops)} 个"
            + ("，含自我瓦解风险。" if any(lo.self_dissolving
                                          for lo in ctx.feedback_loops)
               else "，强度尚弱。"))

    if ctx.quant_results:
        q0 = ctx.quant_results[0]
        parts.append(
            f"量化测算显示，{namer.seg(q0.target)}的{q0.metric}约 "
            f"{fmt_range(q0.result_low, q0.result_high, q0.result_unit)}"
            f"（{q0.method.zh}）。")
    if ctx.quant_refusals:
        parts.append(f"另有 {len(ctx.quant_refusals)} 条路径因数据不足"
                     f"（{refusal_detail}）拒绝计算。")
    if ctx.counter_views:
        parts.append(f"反方质询 {len(ctx.counter_views)} 条并列展示，"
                     "未作裁断，须结合分歧审慎使用。")
    if ctx.failed_checks:
        parts.append(f"未通过校验 {len(ctx.failed_checks)} 项，详见文末声明。")
    return "".join(parts)


def _fallback_evidences(card):
    """evidences 为空时的兜底：把事件来源声明为证据条目（S0 已强制
    source_ids 非空——引用闭包才有得填）。"""
    from L0.enums import EvidenceLevel
    from L0.evidence import Evidence
    out = []
    for i, eid in enumerate(card.source_ids, start=1):
        out.append(Evidence(
            id=eid,
            source_type=EvidenceLevel.B,
            source_title=f"事件来源 #{i}（骨架：语料未入库）",
            locator="corpus_pending#0",
            as_of=card.occurred_at,
            caliber="not_applicable",
            retrieved_at=datetime(2026, 9, 16, 12, 0),
        ))
    return out

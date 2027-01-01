"""L5/s2_chain_locate.py — S2 图谱定位与参数校准（缺陷③的解法落点）

三段式：
  ① 确定性段：调 L2 ChainQuery（真实实现）——
     a. 震中定位：alias_resolve + 下游路径枚举 material_paths；
     b. 参数完备性：uncalibrated_on_paths 检查路径上 cost_share/pass_through
        的校准状态（**真实光伏 params 全未校准 → 生成 ER 待采集清单**）；
  ② 语言组织段：LLM 组织定位说明；
  ③ 组装：定位结果标 INFERENCE（由事件与图谱结构推出）。

案例无关性：本状态不知道"硅料"——环节 id 全部来自 ChainQuery 返回，
deps 传入 l1_root 与 target_segment（由 EventCard.domain 选链）。
"""

from __future__ import annotations

from L0.enums import ClaimType, Confidence, EvidenceLevel
from L0.evidence import EvidenceRequest
from L2.chain_query import ChainQuery
from L5.base import Context, StepError, StepResult

STEP = "S2"


def run(ctx: Context, llm, deps: dict) -> StepResult:
    card = ctx.event_card
    if card is None:
        raise StepError(STEP, "上游缺事件卡", rollback_to="S0")

    l1_root = deps.get("l1_root")
    cq: ChainQuery = deps.get("chain_query") or ChainQuery(l1_root)

    target = deps.get("target_segment") or ctx.run_meta.get("target_segment")
    if target is None:
        # 震中定位：事件卡 domain 内按别名解析；解析不到用链首环节兜底
        target = cq.alias_resolve(deps.get("target_name", card.domain))
        if target is None:
            # 兜底：默认链的第一个 upstream 环节（骨架策略，正式版由 S1 的
            # ShockVector.target_segment 提供——案例解耦：不 hardcode 任何 id）
            pass  # （链存在性由 ChainQuery 构造时校验）
            upstreams = [
                s for s in _segments_of(cq, card.domain) if s.position == "upstream"
            ]
            if not upstreams:
                raise StepError(
                    STEP, f"链 {card.domain!r} 无上游环节，无法定位震中")
            target = upstreams[0].seg_id
    ctx.run_meta["target_segment"] = target

    # 下游路径枚举（终点=链尾；骨架取到最下游可达环节）
    terminus = deps.get("terminus_segment")
    if terminus is None:
        downs = _segments_of(cq, card.domain)
        terminus = downs[-1].seg_id  # segments 声明序的末位作链尾（约定）
    paths = cq.material_paths(target, terminus, chain_id=card.domain) or [[target]]
    ctx.located_paths = paths

    # ---- 参数完备性：未校准清单 → ER 待采集单 ----
    miss = cq.uncalibrated_on_paths(paths, chain_id=card.domain)
    ctx.uncalibrated_params = [(k, r) for k, r in miss]
    requests = []
    for k, rec in miss:
        requests.append(EvidenceRequest(
            id=f"ER{len(requests) + 1:03d}",
            what=f"{k} 的取值（{rec.caliber}）",
            why=f"路径测算系数校准（method: {rec.method or '未注明'}）",
            min_level=EvidenceLevel.B,
        ))
    ctx.evidence_requests = requests

    # ---- ② 语言组织 ----
    narrative = ""
    try:
        out = llm.complete("s2_narrative", ctx={"located": {
            "target": target,
            "terminus": terminus,
            "n_paths": len(paths),
            "paths_preview": [p[:6] for p in paths[:3]],
            "uncalibrated": [k for k, _ in miss][:8],
            "n_requests": len(requests),
        }})
        narrative = out.get("narrative", "")
    except Exception:
        narrative = f"震中定位 {target}，枚举路径 {len(paths)} 条；未校准参数 {len(miss)} 项已生成采集需求单"

    # ---- ③ 组装 ----
    return StepResult(
        step=STEP, ok=True,
        data={"target": target, "paths": paths, "requests": requests},
        narrative=narrative,
        evidence_ids=tuple(card.source_ids),
        claim_type=ClaimType.INFERENCE,
        confidence=Confidence.MID,
        warnings=(f"路径参数未校准 {len(miss)} 项（已转 S3 待采集）",) if miss else (),
    )


def _segments_of(cq: ChainQuery, chain_id: str):
    """按声明序取环节（chain_query 未暴露排序视图，用私有结构读——
    声明序即 YAML 顺序，链尾约定的实现细节）。"""
    return list(cq._segments[chain_id].values())

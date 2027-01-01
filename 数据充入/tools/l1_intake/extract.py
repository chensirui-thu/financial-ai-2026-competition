# -*- coding: utf-8 -*-
"""tools/l1_intake/extract.py — 抽取层：页面内容 → Candidate 候选（唯一 LLM 步骤）

职责：把 ingest 产出的"一页页内容"，交给 LLM 找出"哪句话说了哪个参数"，
输出带完整证据链的候选（值 + 原文串 + 摘录 + 定位），交给 validate 五门。

关键设计：
- **全链路唯一使用 LLM 的一步**（"抽取在 LLM、校验与落盘在纯 Python"的分界）；
- **数字纪律（2026-09-21 修订）**：允许 LLM 做**简易推算**（扣减、加总、
  求占比这类一步到位的四则运算——如"总成本 100，电力 40、硅粉 25，
  其余=100-40-25"），但推算必须：
    ① 给出算式 derivation（小数制，只允许 + - * / 与括号）；
    ② 给出算式原料 derivation_inputs（逐个为原文数字串）；
  Python 侧双重兜底：derivation 门独立复算（算错即拦）+ backlink 门
  原料逐个回链（原料编造即拦）。**推算错误不可入库**——灵活性与
  可追溯性兼得；
- **目标驱动**：抽什么由 params 条目驱动（29 条键 + method 指引 + 口径一起
  进 prompt）——"method 就是需求清单"；
- **预筛省 token**：纯 Python 关键词粗筛（繁简兼容），只把相关页送 LLM；
- **双通道**：text（页面文本）/ vision（渲染图直读——扫描页/图表页）；
- 单条解析失败只计数不阻塞；LLM 调用失败由 L4 重试，仍失败则跳过该页。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Sequence

from L2.chain_query import ChainQuery
from L4.client import PromptRegistry, PromptSpec

from .ingest import PageContent
from .schemas import Candidate, SourceRef

__all__ = [
    "ExtractError",
    "ExtractTarget",
    "ExtractResult",
    "build_targets",
    "format_targets",
    "prescreen_pages",
    "register_extract_prompt",
    "extract_from_page",
    "extract_document",
]


class ExtractError(Exception):
    """抽取层错误（目标构建失败等）。"""


# ---------------------------------------------------------------------------
# 抽取目标（由 params 驱动）
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ExtractTarget:
    target_key: str
    param_name: str
    method: str          # 校准指引（怎么找）
    caliber: str         # 口径（拟写入口径提示）
    current_value: str   # "null" 或现值


def build_targets(
    cq: ChainQuery, chain_id: str | None = None
) -> list[ExtractTarget]:
    """从 params 全量条目构建抽取目标清单（键 + method + 口径）。"""
    out: list[ExtractTarget] = []
    for rec in cq.all_params(chain_id):
        out.append(ExtractTarget(
            target_key=rec.param_key,
            param_name=rec.param_key.rsplit(".", 1)[-1],
            method=(rec.method or "").strip(),
            caliber=rec.caliber,
            current_value="null" if rec.value is None else str(rec.value),
        ))
    if not out:
        raise ExtractError("目标清单为空——params 里没有条目？")
    return out


def format_targets(targets: Sequence[ExtractTarget], method_max: int = 58) -> str:
    """目标清单 → prompt 文本（method 摘要进提示，控制 token）。"""
    lines = []
    for i, t in enumerate(targets, 1):
        m = t.method if len(t.method) <= method_max else t.method[:method_max] + "…"
        lines.append(
            f"{i}. {t.target_key} | 口径: {t.caliber} | 怎么找: {m or '按参数名理解'}"
        )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 预筛（纯 Python，繁简兼容）
# ---------------------------------------------------------------------------

_PRESCREEN_KEYWORDS: tuple[str, ...] = (
    "成本构成", "营业成本", "營業成本", "成本占比", "成本佔比", "占营业", "佔營業",
    "直接材料", "原材料",
    "工业硅", "工業硅", "金属硅", "金屬硅",
    "产能", "產能", "集中度", "市占", "市佔", "占有率", "佔有率", "前五", "CR5",
    "扩产", "擴產", "投产", "投產", "在建", "达产", "達產",
    "银耗", "銀耗", "银浆", "銀漿", "单耗", "單耗",
    "渗透率", "滲透率", "双玻", "雙玻",
    "装机", "裝機", "组件价格", "組件價格",
    "毛利率", "产能利用率", "產能利用率",
)


def prescreen_pages(
    pages: Sequence[PageContent],
    keywords: Sequence[str] | None = None,
) -> list[PageContent]:
    """关键词粗筛：命中任一关键词的页送抽取（无文本层页不在此列）。"""
    kws = tuple(keywords) if keywords else _PRESCREEN_KEYWORDS
    return [
        p for p in pages
        if p.text and any(k in p.text for k in kws)
    ]


# ---------------------------------------------------------------------------
# Prompt 注册（L4 体系）
# ---------------------------------------------------------------------------

EXTRACT_SCHEMA: dict = {"candidates": {"type": "list", "required": True}}

_SYSTEM = (
    "你是产业链数据提取器。你的本职是抄录——把原文里真实出现的数字找出来。"
    "在明确允许时，你也可以做一步到位的简易推算（扣减/加总/求占比这类"
    "四则运算），但必须给出算式与算式里用到的每个原文数字串；"
    "你的每条输出都会经过原文回链核对与算式独立复算（对不上即被系统拒收），"
    "所以：数字必须真实来自原文，算不明白就不输出。"
)

_TEMPLATE = """从下面这页文档中，找出与【目标参数清单】直接相关的数字，为每个命中输出一条候选。

【目标参数清单】（target_key | 拟写入口径 | 怎么找）：
{targets_text}

【本页内容】（第 {page} 页，来自文档：{source_file}）：
{page_text}

【输出格式】只返回一个 JSON 对象：
{{"candidates": [{{"target_key": "清单里的键（逐字一致）", "value": 数字（小数制）, "value_raw": "原文字符串", "unit": "原文单位", "caliber": "口径", "quote": "原文句子", "confidence": 0.0, "note": "", "derivation": "", "derivation_inputs": []}}]}}

两种候选形态（二选一）：

【形态一·直接抄录】（默认，优先用这个）：
- value 是原文里真实出现的数字（小数制："55.2%"→0.552）；
- value_raw 是它在原文中的逐字数字串（如 "55.2%"）；
- derivation 留空字符串，derivation_inputs 留空数组。

【形态二·简易推算】（仅当参数需要的数据原文没有直接给出、但可由原文数字算出时）：
- value 是推算结果（小数制）；
- value_raw 留空字符串；
- derivation 是算式（只允许数字、+ - * / 与括号，用小数制；如 "1 - 0.40 - 0.25"）；
- derivation_inputs 是算式里用到的每个原文数字串（如 ["40%", "25%"]，逐个必须在原文出现）；
- note 里写一句推算说明（如 "总成本扣除电力与硅粉后的余项"）；
- 例：原文"电力约40%，硅粉约25%" → 要算"其余项占比" →
  value=0.35, derivation="1 - 0.40 - 0.25", derivation_inputs=["40%","25%"]。

硬性规则：
1. target_key 必须与清单逐字一致；不确定对应哪个参数，就不要输出；
2. quote 是原文句子的逐字摘录（直接抄录时必须包含 value_raw；推算时须包含
   derivation_inputs 的原料）——系统会拿它回链核对原文，编造必被拒收；
3. unit 照抄原文单位（如 "mg/W"、"mg/片"、"%"、"万吨/年"、"个月"），原文没写就留空字符串；
   **单位与目标口径不一致的数字宁可不输出**——例如口径要 "mg/片" 而原文是 "mg/W"，那是两个不同
   的单位（每瓦 vs 每片），不要换算、不要输出；
4. caliber 优先用目标清单里的口径词条；若原文写明其他口径，按原文填写；
5. 取【本报告期/本期】数字，不要上年同期；同一数字若有多个口径，输出多条、各自注明；
6. 推算只做一步四则运算，不做多步推导、不做跨页拼凑；算不准就留空；
7. 找不到相关数字就返回 {{"candidates": []}}——不要凑数，不要推测。"""


def register_extract_prompt(registry: PromptRegistry) -> None:
    """注册抽取提示词（idempotent：已注册则跳过）。"""
    if "intake_extract" in registry.names():
        return
    registry.register(PromptSpec(
        name="intake_extract",
        system=_SYSTEM,
        template=_TEMPLATE,
        response_schema=EXTRACT_SCHEMA,
        allow_numbers=True,   # 见模块 docstring：候选数字由 backlink 门兜底
        max_ctx_items=120,
    ))


# ---------------------------------------------------------------------------
# 单页 / 整文档抽取
# ---------------------------------------------------------------------------

def _conf(v) -> float:
    try:
        return min(1.0, max(0.0, float(v)))
    except (TypeError, ValueError):
        return 0.5


def _item_to_candidate(
    item: dict,
    page: PageContent,
    valid_keys: set[str],
    source_file: str,
    sha256: str,
    source_level: str,
    as_of: str,
    kind: str,
) -> Candidate:
    """单条 LLM 返回 → Candidate（结构不对即抛，由调用方计数丢弃）。"""
    key = str(item.get("target_key") or "").strip()
    if key not in valid_keys:
        raise ExtractError(f"幻觉 target_key: {key!r}")
    v = item.get("value")
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ExtractError(f"value 非数值: {v!r}")
    deriv = str(item.get("derivation") or "").strip()
    raw_inputs = item.get("derivation_inputs") or []
    if isinstance(raw_inputs, str):
        raw_inputs = [raw_inputs] if raw_inputs.strip() else []
    deriv_inputs = tuple(
        str(s).strip() for s in raw_inputs if str(s).strip()
    )
    return Candidate(
        target_key=key,
        value=float(v),
        value_raw=str(item.get("value_raw") or "").strip(),
        caliber=str(item.get("caliber") or "").strip(),
        as_of=as_of,
        unit=str(item.get("unit") or "").strip(),
        source=SourceRef(
            file=source_file,
            sha256=sha256,
            page=page.page,
            quote=str(item.get("quote") or "").strip(),
            source_level=source_level,
            kind=kind,
            render_path=page.render_path if kind == "vision" else "",
        ),
        note=str(item.get("note") or "").strip(),
        derivation=deriv,
        derivation_inputs=deriv_inputs if deriv else (),
        extractor_confidence=_conf(item.get("confidence")),
    )


def extract_from_page(
    page: PageContent,
    targets: Sequence[ExtractTarget],
    llm,                                    # L4 客户端（complete 接口）
    *,
    source_file: str,
    sha256: str,
    source_level: str,
    as_of: str,
    kind: str = "text",
    prompt_name: str = "intake_extract",
    max_chars: int = 6000,
) -> tuple[list[Candidate], int]:
    """单页抽取 → (候选列表, 被丢弃的坏条目数)。

    kind="text"   送页面文本；
    kind="vision" 送页面渲染图（同页文本仍作为 ctx 参照，可为空）。
    """
    text = page.text
    if len(text) > max_chars:
        text = text[:max_chars] + "\n……（本页文本过长，已截断）"
    ctx = {
        "targets_text": format_targets(targets),
        "page": page.page if page.page is not None else "-",
        "source_file": source_file,
        "page_text": text,
    }
    images = (
        [page.render_path]
        if kind == "vision" and page.render_path
        else None
    )
    raw = llm.complete(prompt_name, ctx=ctx, images=images)

    items = raw.get("candidates") or []
    valid_keys = {t.target_key for t in targets}
    out: list[Candidate] = []
    bad = 0
    for item in items:
        try:
            out.append(_item_to_candidate(
                item, page, valid_keys, source_file, sha256,
                source_level, as_of, kind,
            ))
        except Exception:  # noqa: BLE001 —— 单条坏不阻塞
            bad += 1
    return out, bad


@dataclass
class ExtractResult:
    candidates: list[Candidate] = field(default_factory=list)
    pages_total: int = 0
    pages_screened: int = 0      # 预筛命中的总页数（截断前；token 成本估算用）
    pages_extracted: int = 0     # 实际完成抽取的页数
    bad_items: int = 0           # 被丢弃的坏条目
    llm_errors: int = 0          # 调用失败（重试后仍失败）的页数


def extract_document(
    pages: Sequence[PageContent],
    llm,
    *,
    source_file: str,
    sha256: str,
    targets: Sequence[ExtractTarget],
    source_level: str = "B",
    as_of: str = "",
    vision: bool = False,
    prescreen: bool = True,
    keywords: Sequence[str] | None = None,
    max_pages: int | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> ExtractResult:
    """整份文档抽取：预筛 → 逐页 LLM → 候选汇总。

    vision=True 时，无文本层但有渲染图的页走视觉通道（表格/扫描页）。
    max_pages：最多抽取的页数（控制 token 成本；对预筛结果截断）。
    progress：可选的进度回调 (已完成页数, 总页数)——CLI 用于显示进度。
    """
    res = ExtractResult(pages_total=len(pages))
    text_pages = [p for p in pages if p.text]
    if prescreen:
        text_pages = prescreen_pages(text_pages, keywords)
    todo: list[tuple[PageContent, str]] = [(p, "text") for p in text_pages]
    if vision:
        todo += [
            (p, "vision") for p in pages
            if not p.text and p.render_path
        ]
    res.pages_screened = len(todo)     # 预筛命中总数（截断前）
    if max_pages is not None and len(todo) > max_pages:
        todo = todo[:max_pages]
    total = len(todo)
    for i, (p, kind) in enumerate(todo, 1):
        try:
            cands, bad = extract_from_page(
                p, targets, llm,
                source_file=source_file, sha256=sha256,
                source_level=source_level, as_of=as_of, kind=kind,
            )
            res.candidates.extend(cands)
            res.bad_items += bad
            res.pages_extracted += 1
        except Exception:  # noqa: BLE001 —— 单页失败不阻塞整份
            res.llm_errors += 1
        finally:
            if progress is not None:
                progress(i, total)
    return res

"""L5/base.py — 流程骨架：Context / StepResult / Pipeline 引擎 / 回退控制 / trace

说明书 §2.6：Context 字段设计由模块2（金融逻辑）定，实现强化归模块3。
本文件交付"契约 + 最小完整实现"——模块3 可替换加强（加并发/日志钩子），
但 Context/StepResult 字段结构冻结（改结构 = 全链返工）。

三件套：
    Context     跨状态公文包：S0 放事件卡，S2 放定位与需求单，
                S3 放证据集……各步读上一步、写自己的格子；
    StepResult  统一单步返回：data（结构化）+ narrative（LLM 组织的表述）
                + evidence_ids + claim_type + 断言失败信息；
    Pipeline    状态机引擎：跑 S0→S7、每步出口断言 fail-fast、
                回退预算（每状态最多 2 次）、trace.jsonl 落盘。

trace 纪律（可复现的最终证据链）：
    每步一条 JSONL：step 名 / 输入摘要 / StepResult 摘要 / 耗时 /
    回退标记 / LLMCallRecord 列表。时间戳由调用方显式传入
    （Pipeline(…, now=…)），引擎内零隐式时间——测试可复现的底线。
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable

from L0.enums import ClaimType, Confidence
from L4.client import LLMCallRecord

__all__ = [
    "Context",
    "StepResult",
    "StepError",
    "Step",
    "Pipeline",
    "RETRY_BUDGET",
]


#: 回退预算：同一状态最多执行 2 次重试（说明书 S6 纪律）
RETRY_BUDGET = 2


class StepError(Exception):
    """状态出口断言失败（fail-fast）：带 step 名与回退目标。"""

    def __init__(self, step: str, message: str, rollback_to: str | None = None):
        self.step = step
        self.rollback_to = rollback_to
        super().__init__(f"[{step}] {message}" + (
            f"（回退目标: {rollback_to}）" if rollback_to else ""))


@dataclass
class Context:
    """跨状态公文包（字段结构由模块2 冻结，模块3 不得增删）。

    各状态的读写约定：
        S0 写 event_card / raw_event_text
        S1 写 shock_vectors
        S2 写 located_paths / evidence_requests / uncalibrated_params
        S3 写 evidences / data_gaps / counter_views
        S4 写 conduction_paths / block_points / feedback_loops
        S5 写 quant_results（未校准拒绝时写 quant_refusals）
        S6 写 failed_checks / retry_counts
        S7 读全部写 report / report_bundle
    其余字段（run_meta 等）为运行元信息。
    """

    # ---- 输入 ----
    raw_event_text: str = ""
    domain: str = ""                      # 产业链域（pv / copper / auto…→选 L1 链）

    # ---- 各步产出 ----
    event_card: Any | None = None         # L0 EventCard
    shock_vectors: list = field(default_factory=list)      # L0 ShockVector
    located_paths: list = field(default_factory=list)      # list[list[str]]（环节id）
    evidence_requests: list = field(default_factory=list)  # L0 EvidenceRequest
    uncalibrated_params: list = field(default_factory=list)  # [(key, ParamRecord)]
    evidences: list = field(default_factory=list)          # L0 Evidence
    data_gaps: list = field(default_factory=list)          # L0 DataGap
    counter_views: list = field(default_factory=list)      # L0 CounterView
    conduction_paths: list = field(default_factory=list)   # L0 ConductionPath
    block_points: list = field(default_factory=list)       # 传导路径阻断点 id 列表
    feedback_loops: list = field(default_factory=list)     # L0 FeedbackLoop（环）
    firm_impacts: list = field(default_factory=list)       # 企业影响 dict（层级维）
    quant_results: list = field(default_factory=list)      # L0 QuantResult
    quant_refusals: list = field(default_factory=list)     # 拒绝计算记录（铁律留痕）
    failed_checks: list = field(default_factory=list)      # S6 未通过项
    report: Any | None = None             # L0 Report
    report_bundle: Any | None = None      # L0 ReportBundle

    # ---- 运行元信息 ----
    run_meta: dict = field(default_factory=dict)           # 状态产出叙述等

    def snapshot_digest(self) -> dict:
        """进 trace 的上下文摘要（键 → 条数/类型名，不含全文——可分发）。"""
        digests = {}
        for k in ("event_card", "report", "report_bundle"):
            v = getattr(self, k)
            if v is not None:
                digests[k] = type(v).__name__
        for k in ("shock_vectors", "located_paths", "evidence_requests",
                  "uncalibrated_params", "evidences", "data_gaps",
                  "counter_views", "conduction_paths", "feedback_loops",
                  "firm_impacts", "quant_results", "quant_refusals",
                  "failed_checks"):
            v = getattr(self, k)
            if v:
                digests[k] = len(v)
        return digests


@dataclass(frozen=True)
class StepResult:
    """单步统一返回（结构冻结）。"""

    step: str
    ok: bool
    data: Any = None                      # 结构化产出（进 Context 的格子）
    narrative: str = ""                   # LLM 组织的表述（给人读）
    evidence_ids: tuple[str, ...] = ()    # 本步引用证据
    claim_type: ClaimType = ClaimType.INFERENCE
    confidence: Confidence = Confidence.MID
    warnings: tuple[str, ...] = ()        # 降级/缺口提示（不致命）


#: 状态函数签名：run(ctx, llm, deps) -> StepResult
Step = Callable[[Context, Any, dict], StepResult]


class Pipeline:
    """S0→S7 固定状态机引擎。

    用法：
        pipe = Pipeline(steps=ordered_steps, trace_path=..., now=固定时间)
        result_ctx, failed = pipe.run(ctx)

    引擎职责：
    1. 顺序执行（写死，LLM 无规划权）；
    2. StepError 按其 rollback_to 回退（预算 RETRY_BUDGET），超预算终止
       并如实标记 failed（"该结论未通过校验"进报告）；
    3. 每步落一条 trace JSONL（含 LLM 调用记录）。

    模块3 可在子类加钩子（before_step/after_step）做增强，不得改字段。
    """

    def __init__(
        self,
        steps: list[tuple[str, Step]],
        trace_path: str | os.PathLike[str] | None = None,
        now: datetime | None = None,
        clock: Callable[[], float] = time.monotonic,
        progress_fn: Callable[[str], None] | None = None,
    ):
        self.steps = steps
        self.trace_path = os.fspath(trace_path) if trace_path else None
        self._now = now
        self._clock = clock
        self.retry_counts: dict[str, int] = {}
        self.trace_rows: list[dict] = []
        # 进度回调：CLI 传 print 实时上屏；测试传 None 保持安静
        self._progress = progress_fn or (lambda msg: None)

    # ------------------------------------------------------------------
    def run(self, ctx: Context, llm: Any, deps: dict | None = None) -> tuple[Context, str | None]:
        """跑完返回 (ctx, None)；中途失败终止返回 (ctx, "失败步骤名")。"""
        deps = deps or {}
        idx = 0
        while idx < len(self.steps):
            name, fn = self.steps[idx]
            self._progress(f"[{name}] 运行中…")   # 实时上屏（真实 LLM 模式下不再沉默）
            t0 = self._clock()
            llm_calls: list[LLMCallRecord] = []
            try:
                # 包装 llm：截获本步的调用记录（不动客户端本身）
                result = fn(ctx, _LLMTap(llm, llm_calls), deps)
                if not result.ok:
                    raise StepError(name, f"StepResult.ok=False: {result.warnings}")
            except StepError as e:
                self._trace(name, ctx, None, llm_calls, t0, error=str(e))
                target = e.rollback_to
                if target is None:
                    return ctx, name  # 无回退目标：终止
                used = self.retry_counts.get(target, 0) + 1
                self.retry_counts[target] = used
                if used > RETRY_BUDGET:
                    ctx.failed_checks.append(
                        f"状态 {target} 回退预算（{RETRY_BUDGET} 次）耗尽："
                        f"{e}——该结论未通过校验，如实终止")
                    return ctx, name
                idx = self._index_of(target)
                if idx is None:
                    return ctx, name
                continue
            self._trace(name, ctx, result, llm_calls, t0)
            idx += 1
        return ctx, None

    def _index_of(self, name: str) -> int | None:
        for i, (n, _) in enumerate(self.steps):
            if n == name:
                return i
        return None

    # ------------------------------------------------------------------
    def _trace(
        self,
        step: str,
        ctx: Context,
        result: StepResult | None,
        llm_calls: list[LLMCallRecord],
        t0: float,
        error: str | None = None,
    ) -> None:
        row = {
            "step": step,
            "ok": result.ok if result else False,
            "ctx_digest": ctx.snapshot_digest(),
            "narrative": (result.narrative[:200] if result and result.narrative else ""),
            "claim_type": (result.claim_type.value if result else None),
            "evidence_ids": (list(result.evidence_ids) if result else []),
            "warnings": (list(result.warnings) if result else []),
            "error": error,
            "latency_ms": round((self._clock() - t0) * 1000, 1),
            "retry_used": self.retry_counts.get(step, 0),
            "llm_calls": [r.to_dict() for r in llm_calls],
            "ts": (self._now.isoformat() if self._now else None),
        }
        self.trace_rows.append(row)
        if self.trace_path:
            os.makedirs(os.path.dirname(self.trace_path) or ".", exist_ok=True)
            with open(self.trace_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")


class _LLMTap:
    """透明包装：states 拿到的是它，complete() 转发真客户端并截获记录。

    失败也截获：complete 抛错时，把已在客户端 trace_records 里累积的
    失败记录（含重试过程）拷进 sink 再上抛——"LLM 失败不阻塞管道"
    但**失败必须在 trace 里可见**（观测性纪律：静默兜底=不可审计）。
    """

    def __init__(self, inner: Any, sink: list[LLMCallRecord]):
        self._inner = inner
        self._sink = sink

    def complete(self, prompt_name: str, ctx: dict, schema: dict | None = None) -> dict:
        n_before = len(getattr(self._inner, "trace_records", []) or [])
        try:
            out = self._inner.complete(prompt_name, ctx, schema)
        finally:
            records = getattr(self._inner, "trace_records", []) or []
            self._sink.extend(records[n_before:])
        return out

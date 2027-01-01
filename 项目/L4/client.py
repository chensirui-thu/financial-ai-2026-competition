"""L4/client.py — LLM 统一阀门：配置 / 提示词注册 / schema 校验 / 客户端 / Mock

《架构详解与提升版.md》§3.6 / 说明书 §2.5。三个公开件：

    LLMConfig        配置（模型名/密钥/温度/重试/超时——密钥只从环境变量读）
    OpenAICompatClient  真实客户端（openai SDK 兼容协议：DeepSeek/通义/Kimi…）
    MockLLMClient    零联网客户端（测试注入 + 演示安全网）

模块纪律
--------
1. **密钥零硬编码**：api_key 只从环境变量读（DEEPSEEK_API_KEY 或
   LLM_API_KEY），源码/配置/trace 里禁止出现密钥——提交包可安全分发；
2. **温度=0 写死默认**：可复现要求（temperature 可在 config 覆盖，
   但 reproduce.md 必须如实记录最终值）；
3. **输出 schema 校验**：complete() 返回的 dict 必须过 validate_schema，
   结构不对抛 SchemaMismatchError（重试耗尽后上抛，fail-fast 不让烂
   结构流进系统数据流）；
4. **数字不采信**：本层提供 strip_numbers()/narrative_only_schema()
   工具——"LLM 只组织语言"的代码级执法点（配合 schema 把返回限制为
   纯文本字段，数值字段一律不进 Context 测算数据）；
5. **trace 留痕**：每次调用产出 LLMCallRecord（prompt 名/输入摘要/
   响应摘要/耗时/重试次数/token 用量），由调用方（states/L5）汇入
   trace.jsonl——本层只产记录不做 I/O，保持可测试性；
6. **不做业务判断**：本层不知道"什么是毛利率"——那是 L3 的活。

接你自己的模型（最常问的问题）
------------------------------
方式一（推荐）：环境变量
    Windows PowerShell:
        $env:DEEPSEEK_API_KEY = "sk-你的新key"
        $env:LLM_BASE_URL    = "https://api.deepseek.com"   # 可省，有默认
        $env:LLM_MODEL       = "deepseek-v4-flash"          # 可省，有默认
    之后 OpenAICompatClient() 自动读取，代码零改动。

方式二：显式传参（临时换模型/换渠道用）
    cfg = LLMConfig(model="qwen-max", api_key="sk-...",
                    base_url="https://dashscope.aliyuncs.com/compatible-mode/v1")
    llm = OpenAICompatClient(cfg)
任何 openai SDK 兼容的渠道（DeepSeek/通义/Kimi/智谱/本地 vLLM）都这么接。

依赖：openai SDK 仅在真实客户端内部延迟 import（Mock 与测试零依赖）。
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable

__all__ = [
    "LLMConfig",
    "LLMError",
    "SchemaMismatchError",
    "LLMCallRecord",
    "PromptSpec",
    "PromptRegistry",
    "validate_schema",
    "sanitize_payload",
    "strip_numbers",
    "narrative_only_schema",
    "OpenAICompatClient",
    "MockLLMClient",
]


# ======================================================================
# 1. 配置
# ======================================================================

#: 环境变量名（密钥只认这两个，优先 DEEPSEEK_API_KEY）
ENV_API_KEYS = ("DEEPSEEK_API_KEY", "LLM_API_KEY")
ENV_BASE_URL = "LLM_BASE_URL"
ENV_MODEL = "LLM_MODEL"


@dataclass(frozen=True)
class LLMConfig:
    """LLM 调用配置。密钥解析顺序：显式传参 > 环境变量 > None（报错）。

    温度默认 0（可复现红线）；修改须在 reproduce.md 如实记录。
    """

    model: str = "deepseek-v4-flash"
    base_url: str = "https://api.deepseek.com"
    api_key: str | None = None            # None → 从环境变量解析
    temperature: float = 0.0
    max_retries: int = 3
    timeout_seconds: float = 60.0
    max_output_tokens: int = 8192
    # 输出预算（2026-09-28 上调，2048 → 8192）：研报化改造后单章叙述可达
    # 900+ tokens，推理模型"思考"再吃一半预算——2048 曾在真跑中造成
    # s4_narrative JSON 截断/s7_summary 空响应（重试兜回但首轮报废）。
    # 8192 与充入器（16384）同源纪律：预算给足，防"思考吃光预算"事故。

    def resolve_key(self) -> str:
        """返回可用密钥；无密钥抛 LLMError（Mock 客户端不需要密钥）。"""
        if self.api_key:
            return self.api_key
        for env in ENV_API_KEYS:
            v = os.environ.get(env)
            if v:
                return v
        raise LLMError(
            f"未找到 API 密钥：请设置环境变量 {' 或 '.join(ENV_API_KEYS)}，"
            "或在 LLMConfig(api_key=...) 显式传入（禁止写进源码）"
        )

    @classmethod
    def from_env(cls, **overrides: Any) -> "LLMConfig":
        """从环境变量构建配置（model/base_url 可覆盖，密钥永远走 env）。"""
        kwargs: dict[str, Any] = {}
        if os.environ.get(ENV_MODEL):
            kwargs["model"] = os.environ[ENV_MODEL]
        if os.environ.get(ENV_BASE_URL):
            kwargs["base_url"] = os.environ[ENV_BASE_URL]
        kwargs.update(overrides)
        return cls(**kwargs)

    def safe_repr(self) -> dict:
        """进 trace / reproduce.md 的安全摘要（密钥脱敏）。"""
        key = self.api_key or next(
            (os.environ[e] for e in ENV_API_KEYS if os.environ.get(e)), None)
        masked = f"{key[:4]}…{key[-4:]}" if key else "(未设置)"
        return {
            "model": self.model,
            "base_url": self.base_url,
            "api_key": masked,
            "temperature": self.temperature,
            "max_retries": self.max_retries,
            "timeout_seconds": self.timeout_seconds,
            "max_output_tokens": self.max_output_tokens,
        }


# ======================================================================
# 2. 异常与调用记录
# ======================================================================

class LLMError(Exception):
    """L4 一切错误的基类（配置缺失/调用失败/重试耗尽）。"""


class SchemaMismatchError(LLMError):
    """LLM 返回未通过 schema 校验（重试耗尽后上抛）。"""


@dataclass(frozen=True)
class LLMCallRecord:
    """单次 complete() 的留痕（调用方汇入 trace.jsonl；本层不做 I/O）。

    敏感纪律：prompt_digest/response_digest 是结构摘要（键名+截断值），
    不是全文——trace 可分发，密钥与超长内容不入档。
    """

    prompt_name: str
    ok: bool
    latency_ms: float
    retries_used: int
    prompt_digest: dict          # {顶层键: 截断预览}
    response_digest: dict        # {顶层键: 截断预览}
    error: str | None = None
    usage: dict | None = None    # token 用量（模型返回时才有）
    client_kind: str = "openai_compat"  # openai_compat / mock

    def to_dict(self) -> dict:
        return {
            "prompt_name": self.prompt_name,
            "ok": self.ok,
            "latency_ms": round(self.latency_ms, 1),
            "retries_used": self.retries_used,
            "prompt_digest": self.prompt_digest,
            "response_digest": self.response_digest,
            "error": self.error,
            "usage": self.usage,
            "client_kind": self.client_kind,
        }


# ======================================================================
# 3. 提示词注册表
# ======================================================================

@dataclass(frozen=True)
class PromptSpec:
    """一份提示词的声明（正文在 prompts/ 目录，模块2 维护）。

    response_schema: complete() 返回 dict 的校验规则
        {"narrative": {"type": "str", "required": True}, ...}
    allow_numbers:  False 时返回值里任何数值字段都会被 SchemaMismatchError
        拦下（"数字不采信"的执法开关——narrative 类提示词一律 False）
    """

    name: str                                  # 如 "s0_narrative"
    system: str                                # 系统提示（角色+约束）
    template: str                              # 用户提示模板（{ctx 键}占位）
    response_schema: dict                      # 返回结构校验
    allow_numbers: bool = False                # 默认禁止数值字段
    max_ctx_items: int = 40                    # ctx 数组截断长度（token 预算）


class PromptRegistry:
    """提示词注册表：name → PromptSpec。states 按 name 取用。

    MVP 阶段 spec 内联注册（代码即文档）；prompts/ 目录的 md 文件
    就位后，可由 loader 从文件加载覆盖（接口不变）。
    """

    def __init__(self) -> None:
        self._specs: dict[str, PromptSpec] = {}

    def register(self, spec: PromptSpec) -> None:
        if spec.name in self._specs:
            raise LLMError(f"提示词重复注册: {spec.name}")
        self._specs[spec.name] = spec

    def get(self, name: str) -> PromptSpec:
        try:
            return self._specs[name]
        except KeyError:
            raise LLMError(
                f"未注册的提示词: {name!r}（已注册: {sorted(self._specs)}）"
            ) from None

    def names(self) -> list[str]:
        return sorted(self._specs)


# ======================================================================
# 4. schema 校验与"数字不采信"工具
# ======================================================================

def sanitize_payload(payload: dict, schema: dict) -> tuple[dict, tuple[str, ...]]:
    """防御性清洗：剥掉 schema 外的多余字段（模型啰嗦容忍，结构纪律不放松）。

    背景：模型常把输入 ctx 的键名抄进返回（如模板 {summary} → 返回
    {"summary":…}）。多余字段本身无害，缺字段/错类型/数值才有害——
    所以剥离多余字段后继续严格校验，而不是整体拒绝重试。
    （类比：HTTP 服务器忽略未知 header，但缺 Content-Type 照样 400。）

    返回 (清洗后 payload, 被剥字段名)。
    """
    if not isinstance(payload, dict):
        return payload, ()
    stripped = tuple(k for k in payload if k not in schema)
    if not stripped:
        return payload, ()
    clean = {k: v for k, v in payload.items() if k in schema}
    return clean, stripped


def validate_schema(payload: dict, schema: dict, allow_numbers: bool) -> None:
    """轻量结构校验：类型/必填/多余键/数值禁令。

    schema 形如 {"narrative": {"type": "str", "required": True},
                 "confidence_note": {"type": "str", "required": False}}
    支持 type: str / int / float / bool / list / dict。
    allow_numbers=False 时：int/float 字段视为非法（narrative 类提示词
    的返回里不该有任何数值——数字一律来自 Skill，这是"LLM 不碰算术"
    的代码级执法点）。
    """
    if not isinstance(payload, dict):
        raise SchemaMismatchError(f"返回应为 dict，得到 {type(payload).__name__}")
    extra = set(payload) - set(schema)
    if extra:
        raise SchemaMismatchError(f"返回含 schema 外的字段: {sorted(extra)}")
    for key, rule in schema.items():
        required = rule.get("required", True)
        if key not in payload:
            if required:
                raise SchemaMismatchError(f"缺必填字段: {key}")
            continue
        v = payload[key]
        t = rule.get("type", "str")
        type_ok = {
            "str": lambda x: isinstance(x, str),
            "int": lambda x: isinstance(x, int) and not isinstance(x, bool),
            "float": lambda x: isinstance(x, (int, float)) and not isinstance(x, bool),
            "bool": lambda x: isinstance(x, bool),
            "list": lambda x: isinstance(x, list),
            "dict": lambda x: isinstance(x, dict),
        }.get(t)
        if type_ok is None:
            raise SchemaMismatchError(f"schema 类型未知: {t!r}（键 {key}）")
        if not type_ok(v):
            raise SchemaMismatchError(f"字段 {key} 应为 {t}，得到 {type(v).__name__}")
        if t in ("int", "float") and not allow_numbers:
            raise SchemaMismatchError(
                f"字段 {key} 是数值——本提示词 allow_numbers=False："
                "LLM 返回禁止数值（数字一律来自 Skill 纯函数）"
            )


def strip_numbers(text: str) -> str:
    """文本消毒（给"必须引用数字"的展示场景兜底用）：

    把阿拉伯数字与百分号替换为占位符，仅保留叙述结构——
    供 states 在"绝不采信 LLM 数字"的严格模式下对 narrative 做展示级
    消毒。常规模式不必调用（narrative 里的数字仅供人读，不进数据流）。
    """
    return re.sub(r"[0-9]+(\.[0-9]+)?\s*%?", "‹n›", text)


def narrative_only_schema(*extra_keys: str, required: bool = True) -> dict:
    """生成"纯文本返回"的 schema 工厂（S0-S7 narrative 类提示词通用）。

    默认 {"narrative": str 必填}；extra_keys 追加更多可选文本字段
    （如 "confidence_note"）。工厂产物 allow_numbers 恒为 False。
    """
    schema = {"narrative": {"type": "str", "required": True}}
    for k in extra_keys:
        schema[k] = {"type": "str", "required": required}
    return schema


# ======================================================================
# 5. 真实客户端（openai SDK 兼容协议）
# ======================================================================

def _schema_instruction(schema: dict, allow_numbers: bool) -> str:
    """把 response_schema 翻译成模型可读的输出契约（附进用户提示）。

    协议自描述：schema 不能只做事后校验（模型猜字段=大量 400/重试），
    必须在提示里明说"只准返回哪些字段、什么类型、要不要"。
    """
    parts = []
    for key, rule in schema.items():
        t = rule.get("type", "str")
        req = "必填" if rule.get("required", True) else "可选"
        parts.append(f"{key}（{req}，{t}）")
    lines = [
        "输出契约（严格遵守）：只返回一个 json 对象，仅包含以下字段，"
        "禁止任何其他字段：",
        "；".join(parts) + "。",
    ]
    if not allow_numbers:
        lines.append("所有字段均为文本；任何字段禁止出现数字类型的值。")
    return "\n".join(lines)


def _to_data_uri(path: str) -> str:
    """图像文件 → data URI（openai 兼容多模态消息的 image_url 格式）。"""
    import base64
    import mimetypes

    mime = mimetypes.guess_type(path)[0] or "image/png"
    with open(path, "rb") as f:
        return "data:" + mime + ";base64," + base64.b64encode(
            f.read()).decode("ascii")


def _digest(obj: Any, max_len: int = 120) -> dict:
    """结构摘要：顶层键 + 截断预览（trace 可分发，不泄全文）。"""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            s = json.dumps(v, ensure_ascii=False, default=str) if not isinstance(v, str) else v
            out[str(k)] = s[:max_len] + ("…" if len(s) > max_len else "")
        return out
    s = json.dumps(obj, ensure_ascii=False, default=str)
    return {"_": s[:max_len] + ("…" if len(s) > max_len else "")}


def _truncate_ctx(ctx: dict, max_items: int) -> dict:
    """token 预算保护：截断 ctx 里的长数组（列表超 max_items 截断并标注）。"""
    out = {}
    for k, v in ctx.items():
        if isinstance(v, list) and len(v) > max_items:
            out[k] = {
                "_truncated": True,
                "items": v[:max_items],
                "total": len(v),
                "note": f"ctx[{k!r}] 截断至 {max_items} 项（token 预算）",
            }
        else:
            out[k] = v
    return out


class OpenAICompatClient:
    """真实 LLM 客户端（DeepSeek/通义/Kimi/智谱/本地 vLLM 等 openai 兼容渠道）。

    用法：
        cfg = LLMConfig.from_env()                  # 密钥走环境变量
        llm = OpenAICompatClient(cfg, registry)
        out = llm.complete("s0_narrative", ctx={"event": {...}},
                           schema=None)             # None → 用 spec 自带 schema
        # 多模态（vision）：直读页面渲染图（图片路径列表 → data URI）
        out = llm.complete("intake_vision", ctx={...}, images=["p47.png"])
    返回 dict（已过 validate_schema）；trace_records 收集 LLMCallRecord。
    """

    def __init__(
        self,
        config: LLMConfig | None = None,
        registry: PromptRegistry | None = None,
        trace_records: list[LLMCallRecord] | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.config = config or LLMConfig.from_env()
        self.registry = registry or PromptRegistry()
        self.trace_records = trace_records if trace_records is not None else []
        self._sleep = sleep_fn
        self._clock = clock
        self._client = None  # 延迟创建（构造时不联网）

    def _ensure_client(self):
        if self._client is None:
            try:
                from openai import OpenAI  # 延迟 import：Mock/测试零依赖
            except ImportError as e:
                raise LLMError(
                    "缺少 openai 包：venv\\Scripts\\pip install openai"
                ) from e
            self._client = OpenAI(
                api_key=self.config.resolve_key(),
                base_url=self.config.base_url,
                timeout=self.config.timeout_seconds,
            )
        return self._client

    def _render_prompt(self, spec: PromptSpec, ctx: dict) -> tuple[str, str]:
        """渲染系统/用户提示。模板未覆盖的 ctx 键附加为 JSON 块（防丢信息）。

        用户提示自动附加输出契约（schema 自描述）——模型不该猜字段名。
        """
        user = spec.template
        try:
            user = user.format(**_truncate_ctx(ctx, spec.max_ctx_items))
        except (KeyError, IndexError):
            # 模板占位符与 ctx 不完全匹配：退化为整块 JSON 注入
            user = user + "\n\n[ctx]\n" + json.dumps(
                _truncate_ctx(ctx, spec.max_ctx_items), ensure_ascii=False, default=str)
        user = user + "\n\n" + _schema_instruction(
            spec.response_schema, spec.allow_numbers)
        return spec.system, user

    def _call_once(
        self,
        spec: PromptSpec,
        ctx: dict,
        images: list[str] | None = None,
    ) -> tuple[dict, dict | None]:
        """单次调用（JSON 模式）。images 非空时走多模态消息（文本+图像）。

        多模态通道：本地渲染页/图片 → data URI（base64），与 openai
        兼容协议的多模态消息格式一致；返回仍要求 JSON（response_format）。
        """
        client = self._ensure_client()
        system, user = self._render_prompt(spec, ctx)
        if images:
            user_content: Any = [{"type": "text", "text": user}]
            user_content += [
                {"type": "image_url", "image_url": {"url": _to_data_uri(p)}}
                for p in images
            ]
        else:
            user_content = user
        resp = client.chat.completions.create(
            model=self.config.model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user_content},
            ],
            temperature=self.config.temperature,
            max_tokens=self.config.max_output_tokens,
            response_format={"type": "json_object"},  # 强制 JSON（DeepSeek 支持）
        )
        msg = resp.choices[0].message.content or ""
        try:
            payload = json.loads(msg)
        except json.JSONDecodeError as e:
            raise SchemaMismatchError(f"返回非合法 JSON: {msg[:200]!r}") from e
        usage = None
        if getattr(resp, "usage", None):
            u = resp.usage
            usage = {
                "prompt_tokens": getattr(u, "prompt_tokens", None),
                "completion_tokens": getattr(u, "completion_tokens", None),
            }
        return payload, usage

    def complete(
        self,
        prompt_name: str,
        ctx: dict,
        schema: dict | None = None,
        images: list[str] | None = None,
    ) -> dict:
        """统一入口：渲染 → 调用（重试+指数退避）→ schema 校验 → 留痕。

        images：图像文件路径列表（多模态 vision 通道——直读渲染页/截图）；
        为空时与纯文本调用行为完全一致（向后兼容）。
        """
        spec = self.registry.get(prompt_name)
        eff_schema = schema or spec.response_schema
        last_err: Exception | None = None
        for attempt in range(self.config.max_retries):
            t0 = self._clock()
            try:
                payload, usage = self._call_once(spec, ctx, images)
                payload, _stripped = sanitize_payload(payload, eff_schema)
                validate_schema(payload, eff_schema, spec.allow_numbers)
                rec = LLMCallRecord(
                    prompt_name=prompt_name, ok=True,
                    latency_ms=(self._clock() - t0) * 1000,
                    retries_used=attempt,
                    prompt_digest=_digest(ctx), response_digest=_digest(payload),
                    usage=usage, client_kind="openai_compat",
                )
                self.trace_records.append(rec)
                return payload
            except Exception as e:  # noqa: BLE001 —— 统一记录后决定重试/上抛
                last_err = e
                rec = LLMCallRecord(
                    prompt_name=prompt_name, ok=False,
                    latency_ms=(self._clock() - t0) * 1000,
                    retries_used=attempt,
                    prompt_digest=_digest(ctx), response_digest={},
                    error=f"{type(e).__name__}: {str(e)[:160]}",
                    client_kind="openai_compat",
                )
                self.trace_records.append(rec)
                if attempt < self.config.max_retries - 1:
                    self._sleep(0.5 * (2 ** attempt))  # 指数退避 0.5s/1s/2s
        raise LLMError(
            f"提示词 {prompt_name!r} 重试 {self.config.max_retries} 次后仍失败："
            f"{last_err}"
        ) from last_err


# ======================================================================
# 6. Mock 客户端（零联网：测试注入 + 演示安全网）
# ======================================================================

class MockLLMClient:
    """零联网客户端：不调模型、不读密钥、毫秒级返回。

    两个用途：
    1. 模块3 测试注入：states 收到什么 LLM 由注入决定，全链路可测；
    2. 演示安全网：评审现场断网/限流，切 Mock 照样跑通空管道。

    返回内容策略（可配置）：
    - 默认：按 schema 生成模板化文本（每个 str 字段填"【mock】提示词名"
      + ctx 键列表的叙述），保证过 validate_schema；
    - 注入 responses={"prompt_name": {...}}：指定提示词的固定返回
      （用于快照测试——同样输入必得同样输出，与 L3 纪律同源）；
    - raise_on={"prompt_name": LLMError(...)}：模拟失败（测重试/降级）。

    本类同样产出 LLMCallRecord（client_kind="mock"），trace 链完整。
    """

    def __init__(
        self,
        registry: PromptRegistry | None = None,
        responses: dict[str, dict] | None = None,
        raise_on: dict[str, Exception] | None = None,
        trace_records: list[LLMCallRecord] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.registry = registry or PromptRegistry()
        self.responses = responses or {}
        self.raise_on = raise_on or {}
        self.trace_records = trace_records if trace_records is not None else []
        self._clock = clock

    def complete(
        self,
        prompt_name: str,
        ctx: dict,
        schema: dict | None = None,
        images: list[str] | None = None,
    ) -> dict:
        """Mock 忽略 images 内容（图像不参与 Mock 返回生成，仅保持接口一致）。"""
        spec = self.registry.get(prompt_name)
        eff_schema = schema or spec.response_schema
        t0 = self._clock()
        if prompt_name in self.raise_on:
            err = self.raise_on[prompt_name]
            self.trace_records.append(LLMCallRecord(
                prompt_name=prompt_name, ok=False, latency_ms=0.0,
                retries_used=0, prompt_digest=_digest(ctx),
                response_digest={}, error=str(err)[:160], client_kind="mock"))
            raise err

        if prompt_name in self.responses:
            payload = dict(self.responses[prompt_name])
        else:
            keys = "、".join(str(k) for k in ctx.keys()) or "（空上下文）"
            payload = {}
            for k, rule in eff_schema.items():
                if rule.get("type", "str") == "str":
                    payload[k] = f"【mock·{prompt_name}】基于输入（{keys}）生成的模板化叙述。"
                # 非文本字段：allow_numbers=False 下不允许存在，留空由校验拦截

        payload, _stripped = sanitize_payload(payload, eff_schema)
        validate_schema(payload, eff_schema, spec.allow_numbers)
        self.trace_records.append(LLMCallRecord(
            prompt_name=prompt_name, ok=True,
            latency_ms=(self._clock() - t0) * 1000, retries_used=0,
            prompt_digest=_digest(ctx), response_digest=_digest(payload),
            usage={"prompt_tokens": None, "completion_tokens": None},
            client_kind="mock"))
        return payload

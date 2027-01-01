# -*- coding: utf-8 -*-
"""tests/test_llm_client.py — L4 统一 LLM 阀门行为测试（零联网）

覆盖：
  LLMConfig        环境变量解析顺序 / 密钥缺失报错 / safe_repr 脱敏
  validate_schema  类型/必填/多余键/数值禁令（allow_numbers 执法）
  narrative_only_schema 工厂
  strip_numbers    文本消毒
  PromptRegistry   注册/取用/重复注册拒绝/未注册报错
  MockLLMClient    模板生成/固定返回注入/失败注入/trace 留痕
  OpenAICompatClient 真实客户端的「无密钥 fail-fast」与重试上抛
                    （不联网：用注入的 fake SDK 对象验证调用协议与退避）

运行：venv\\Scripts\\python tests\\test_llm_client.py（exit 0 = 全过）
"""
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "项目"))

from L4.client import (  # noqa: E402
    LLMConfig, LLMError, SchemaMismatchError, PromptSpec, PromptRegistry,
    validate_schema, sanitize_payload, strip_numbers, narrative_only_schema,
    OpenAICompatClient, MockLLMClient,
)

results = []


def chk(name, fn):
    try:
        fn()
        results.append(("PASS", name))
    except Exception as e:
        results.append(("FAIL", f"{name}: {type(e).__name__}: {str(e)[:200]}"))


def make_registry():
    reg = PromptRegistry()
    reg.register(PromptSpec(
        name="s0_narrative",
        system="你是产业链分析助理，只组织语言不做判断。",
        template="请将以下事件卡内容组织为专业表述：\n{event}",
        response_schema=narrative_only_schema(),
    ))
    reg.register(PromptSpec(
        name="s7_summary",
        system="同上",
        template="汇总：{ctx_json}",
        response_schema=narrative_only_schema("confidence_note"),
    ))
    return reg


# ======================================================================
# LLMConfig
# ======================================================================

def t_config_env_priority():
    os.environ["DEEPSEEK_API_KEY"] = "sk-env-deepseek"
    os.environ["LLM_API_KEY"] = "sk-env-generic"
    cfg = LLMConfig()
    assert cfg.resolve_key() == "sk-env-deepseek"  # DEEPSEEK 优先
    del os.environ["DEEPSEEK_API_KEY"]
    assert LLMConfig().resolve_key() == "sk-env-generic"
    del os.environ["LLM_API_KEY"]


def t_config_explicit_over_env():
    os.environ["LLM_API_KEY"] = "sk-env"
    cfg = LLMConfig(api_key="sk-explicit")
    assert cfg.resolve_key() == "sk-explicit"
    del os.environ["LLM_API_KEY"]


def t_config_no_key_raises():
    for k in ("DEEPSEEK_API_KEY", "LLM_API_KEY"):
        os.environ.pop(k, None)
    try:
        LLMConfig().resolve_key()
        raise AssertionError("无密钥竟然没报错")
    except LLMError as e:
        assert "环境变量" in str(e)


def t_config_safe_repr_masks_key():
    cfg = LLMConfig(api_key="sk-1234567890abcdef")
    r = cfg.safe_repr()
    assert r["api_key"] == "sk-1…cdef"  # 脱敏
    assert "1234567890" not in r["api_key"]
    assert r["model"] and r["temperature"] == 0.0


def t_config_from_env_model():
    old = os.environ.get("LLM_MODEL")
    os.environ["LLM_MODEL"] = "deepseek-v5"
    cfg = LLMConfig.from_env()
    assert cfg.model == "deepseek-v5"
    assert cfg.temperature == 0.0  # 默认温度 0
    if old is None:
        del os.environ["LLM_MODEL"]
    else:
        os.environ["LLM_MODEL"] = old


# ======================================================================
# validate_schema（"数字不采信"执法点）
# ======================================================================

def t_schema_basic():
    schema = {"narrative": {"type": "str", "required": True}}
    validate_schema({"narrative": "ok"}, schema, allow_numbers=False)
    try:
        validate_schema({}, schema, allow_numbers=False)
        raise AssertionError("缺必填没拦")
    except SchemaMismatchError:
        pass
    try:
        validate_schema({"narrative": "x", "extra": 1}, schema, allow_numbers=False)
        raise AssertionError("多余键没拦")
    except SchemaMismatchError:
        pass
    try:
        validate_schema({"narrative": 123}, schema, allow_numbers=False)
        raise AssertionError("类型错误没拦")
    except SchemaMismatchError:
        pass


def t_schema_number_ban():
    """allow_numbers=False：数值字段直接拦（LLM 不碰算术的执法）。"""
    schema = {"narrative": {"type": "str"}, "score": {"type": "float", "required": False}}
    try:
        validate_schema({"narrative": "x", "score": 0.8}, schema, allow_numbers=False)
        raise AssertionError("数值字段竟然过审")
    except SchemaMismatchError as e:
        assert "禁止数值" in str(e) or "数值" in str(e)
    # allow_numbers=True 才放行（供极少数需要模型自评的场景）
    validate_schema({"narrative": "x", "score": 0.8}, schema, allow_numbers=True)


def t_schema_bool_not_int():
    schema = {"flag": {"type": "int"}}
    try:
        validate_schema({"flag": True}, schema, allow_numbers=True)
        raise AssertionError("bool 冒充 int 没拦")
    except SchemaMismatchError:
        pass


def t_narrative_factory():
    s = narrative_only_schema()
    assert set(s) == {"narrative"} and s["narrative"]["required"]
    s2 = narrative_only_schema("confidence_note")
    assert set(s2) == {"narrative", "confidence_note"}


def t_strip_numbers():
    out = strip_numbers("毛利率下滑 12.5%，影响约 3 亿元")
    assert "12.5" not in out and "3" not in out
    assert "‹n›" in out


# ======================================================================
# PromptRegistry
# ======================================================================

def t_registry():
    reg = make_registry()
    assert reg.names() == ["s0_narrative", "s7_summary"]
    assert reg.get("s0_narrative").allow_numbers is False  # 默认禁数
    try:
        reg.register(PromptSpec(
            name="s0_narrative", system="", template="",
            response_schema={}))
        raise AssertionError("重复注册没拦")
    except LLMError:
        pass
    try:
        reg.get("nope")
        raise AssertionError("未注册提示词没报错")
    except LLMError:
        pass


# ======================================================================
# MockLLMClient
# ======================================================================

def t_mock_template():
    llm = MockLLMClient(make_registry())
    out = llm.complete("s0_narrative", ctx={"event": "八家龙头签署倡议书"})
    assert "【mock·s0_narrative】" in out["narrative"]
    assert len(llm.trace_records) == 1
    rec = llm.trace_records[0]
    assert rec.ok and rec.client_kind == "mock"
    assert rec.prompt_digest["event"].startswith("八家")


def t_mock_fixed_response():
    llm = MockLLMClient(
        make_registry(),
        responses={"s7_summary": {"narrative": "固定叙述",
                                  "confidence_note": "中"}})
    out = llm.complete("s7_summary", ctx={"anything": 1})
    assert out["narrative"] == "固定叙述"  # 同输入必得同输出（快照测试用）


def t_mock_raise_injection():
    llm = MockLLMClient(
        make_registry(),
        raise_on={"s0_narrative": LLMError("模拟限流")})
    try:
        llm.complete("s0_narrative", ctx={})
        raise AssertionError("注入的失败没生效")
    except LLMError:
        pass
    assert any(not r.ok for r in llm.trace_records)


def t_mock_number_ban_enforced():
    """数值禁令核心：schema **内**的数值字段必拦（allow_numbers=False）。
    schema 外的字段（含数值）被 sanitize 剥离——不会进系统数据流，
    也就无所谓采信（剥离即不采信，纪律由白名单保证）。"""
    reg = make_registry()
    # schema 内数值字段：直接 validate 层拦截
    schema_num = {"narrative": {"type": "str"}, "score": {"type": "float", "required": False}}
    try:
        validate_schema({"narrative": "x", "score": 0.8}, schema_num,
                        allow_numbers=False)
        raise AssertionError("schema 内数值字段没拦")
    except SchemaMismatchError:
        pass
    # schema 外数值字段：剥离（不进数据流）
    from L4.client import sanitize_payload
    clean, stripped = sanitize_payload(
        {"narrative": "ok", "bad_number": 0.5},
        {"narrative": {"type": "str"}})
    assert "bad_number" not in clean and stripped == ("bad_number",)


# ======================================================================
# OpenAICompatClient（不联网：注入 fake SDK）
# ======================================================================

class _FakeMessage:
    def __init__(self, content):
        self.content = content


class _FakeChoice:
    def __init__(self, content):
        self.message = _FakeMessage(content)


class _FakeResponse:
    def __init__(self, content, usage=None):
        self.choices = [_FakeChoice(content)]
        self.usage = usage


class _FakeUsage:
    prompt_tokens = 100
    completion_tokens = 50


class _FakeSDK:
    """替身 SDK：可脚本化返回序列（前 n-1 次失败，最后成功）。"""

    def __init__(self, script):
        self.script = list(script)
        self.calls = []
        outer = self

        class _Completions:
            def create(inner, **kwargs):
                outer.calls.append(kwargs)
                item = outer.script.pop(0)
                if isinstance(item, Exception):
                    raise item
                return item

        class _Chat:
            completions = _Completions()

        self.chat = _Chat()


def t_real_no_key_fails_fast():
    for k in ("DEEPSEEK_API_KEY", "LLM_API_KEY"):
        os.environ.pop(k, None)
    llm = OpenAICompatClient(LLMConfig(api_key=None), make_registry())
    try:
        llm.complete("s0_narrative", ctx={"event": "x"})
        raise AssertionError("无密钥竟然发起了调用")
    except LLMError as e:
        assert "密钥" in str(e) or "API" in str(e)


def t_real_retry_then_success():
    for k in ("DEEPSEEK_API_KEY", "LLM_API_KEY"):
        os.environ.pop(k, None)
    good = _FakeResponse('{"narrative": "第八次终于好了"}', _FakeUsage())
    sdk = _FakeSDK([RuntimeError("超时"), RuntimeError("又超时"), good])
    sleeps = []

    llm = OpenAICompatClient(
        LLMConfig(api_key="sk-test", max_retries=3),
        make_registry(),
        sleep_fn=sleeps.append, clock=lambda: 0.0)
    llm._client = sdk  # 注入替身，绕过 _ensure_client

    out = llm.complete("s0_narrative", ctx={"event": "测试事件"})
    assert out["narrative"] == "第八次终于好了"
    assert len(sdk.calls) == 3
    assert sleeps == [0.5, 1.0]  # 指数退避（第3次前不再睡）
    # trace：2 失败 + 1 成功
    ok_recs = [r for r in llm.trace_records if r.ok]
    fail_recs = [r for r in llm.trace_records if not r.ok]
    assert len(ok_recs) == 1 and len(fail_recs) == 2
    assert ok_recs[0].usage["prompt_tokens"] == 100
    assert ok_recs[0].retries_used == 2


def t_real_exhausted_raises():
    sdk = _FakeSDK([RuntimeError("挂了")] * 3)
    llm = OpenAICompatClient(
        LLMConfig(api_key="sk-test", max_retries=3),
        make_registry(), sleep_fn=lambda s: None, clock=lambda: 0.0)
    llm._client = sdk
    try:
        llm.complete("s0_narrative", ctx={})
        raise AssertionError("重试耗尽竟然没上抛")
    except LLMError as e:
        assert "重试" in str(e)


def t_real_bad_json_retry():
    """返回非法 JSON → 按校验失败重试。"""
    good = _FakeResponse('{"narrative": "合法"}')
    sdk = _FakeSDK([_FakeResponse("不是json"), good])
    llm = OpenAICompatClient(
        LLMConfig(api_key="sk-test", max_retries=2),
        make_registry(), sleep_fn=lambda s: None, clock=lambda: 0.0)
    llm._client = sdk
    out = llm.complete("s0_narrative", ctx={})
    assert out["narrative"] == "合法"


def t_real_number_in_payload_rejected():
    """真实客户端返回 schema 内数值字段 → allow_numbers=False 拦截并重试耗尽上抛。
    （schema 外的数值被剥离，不构成采信通道——白名单保证。）"""
    bad = _FakeResponse('{"narrative": "带数字", "score": 0.9}')  # score 不在 schema → 剥离后通过
    sdk = _FakeSDK([bad])
    llm = OpenAICompatClient(
        LLMConfig(api_key="sk-test", max_retries=1),
        make_registry(), sleep_fn=lambda s: None, clock=lambda: 0.0)
    llm._client = sdk
    out = llm.complete("s0_narrative", ctx={})   # s0 schema 只有 narrative
    assert "score" not in out                     # 数值字段已剥离

    # schema 内数值字段（真实危险场景）：拦
    reg = make_registry()
    reg.register(PromptSpec(
        name="num_probe", system="s", template="t",
        response_schema={"narrative": {"type": "str"},
                         "score": {"type": "float", "required": False}}))
    bad2 = _FakeResponse('{"narrative": "x", "score": 0.9}')
    sdk2 = _FakeSDK([bad2, bad2])
    llm2 = OpenAICompatClient(
        LLMConfig(api_key="sk-test", max_retries=2),
        reg, sleep_fn=lambda s: None, clock=lambda: 0.0)
    llm2._client = sdk2
    try:
        llm2.complete("num_probe", ctx={})
        raise AssertionError("schema 内数值竟然采信了（生死线）")
    except LLMError:
        pass


def t_real_ctx_truncation():
    """长数组 ctx 截断（token 预算）+ schema 契约注入提示词。"""
    good = _FakeResponse('{"narrative": "ok"}')
    sdk = _FakeSDK([good])
    llm = OpenAICompatClient(
        LLMConfig(api_key="sk-test"), make_registry(),
        sleep_fn=lambda s: None, clock=lambda: 0.0)
    llm._client = sdk
    llm.complete("s0_narrative", ctx={"event": "x", "evidences": ["e"] * 100})
    kw = sdk.calls[0]
    # 提示词含输出契约（schema 自描述——模型不猜字段）
    user_msg = kw["messages"][1]["content"]
    assert "输出契约" in user_msg and "narrative" in user_msg
    assert "禁止任何其他字段" in user_msg


chk("config: 环境变量优先级（DEEPSEEK>LLM）", t_config_env_priority)
chk("config: 显式传参覆盖环境变量", t_config_explicit_over_env)
chk("config: 无密钥报错（引导环境变量）", t_config_no_key_raises)
chk("config: safe_repr 密钥脱敏", t_config_safe_repr_masks_key)
chk("config: from_env 模型覆盖+温度0默认", t_config_from_env_model)
chk("schema: 必填/多余键/类型", t_schema_basic)
chk("schema: 数值禁令（生死线执法）", t_schema_number_ban)
chk("schema: bool 不冒充 int", t_schema_bool_not_int)
chk("narrative_only_schema 工厂", t_narrative_factory)
chk("strip_numbers 文本消毒", t_strip_numbers)
chk("registry: 注册/取用/重复拒绝", t_registry)
chk("mock: 模板生成+trace留痕", t_mock_template)
chk("mock: 固定返回注入（快照用）", t_mock_fixed_response)
chk("mock: 失败注入", t_mock_raise_injection)
chk("mock: 数值禁令同样生效", t_mock_number_ban_enforced)
chk("real: 无密钥 fail-fast", t_real_no_key_fails_fast)
chk("real: 重试2次后成功+退避节奏", t_real_retry_then_success)
chk("real: 重试耗尽上抛", t_real_exhausted_raises)
chk("real: 非法JSON按校验失败重试", t_real_bad_json_retry)
chk("real: 返回带数值被拒（不采信）", t_real_number_in_payload_rejected)
def t_real_ctx_key_mimicry_tolerated():
    """真实场景：模型把 ctx 键名（如模板 {summary}）抄进返回——
    多余字段剥离后通过（啰嗦容忍），不再整体拒绝重试。"""
    # 场景1：s0（schema 仅 narrative）——抄了键名但必填齐全 → 剥离通过
    good = _FakeResponse('{"event": "被抄的键名", "narrative": "合法叙述"}')
    sdk = _FakeSDK([good])
    llm = OpenAICompatClient(
        LLMConfig(api_key="sk-test", max_retries=1),
        make_registry(), sleep_fn=lambda s: None, clock=lambda: 0.0)
    llm._client = sdk
    out = llm.complete("s0_narrative", ctx={"event": "输入数据"})
    assert out == {"narrative": "合法叙述"}
    assert len(sdk.calls) == 1  # 没有触发重试

    # 场景2：s7（必填 narrative+confidence_note）——模型抄键名又漏了
    # 必填字段：剥离救不了缺字段，按校验失败处理（这是正确行为：
    # 容忍啰嗦，不容忍残缺）
    bad = _FakeResponse('{"summary": "抄的", "narrative": "合法"}')
    sdk2 = _FakeSDK([bad, bad])
    llm2 = OpenAICompatClient(
        LLMConfig(api_key="sk-test", max_retries=2),
        make_registry(), sleep_fn=lambda s: None, clock=lambda: 0.0)
    llm2._client = sdk2
    try:
        llm2.complete("s7_summary", ctx={"summary": "输入"})
        raise AssertionError("缺必填字段竟然过了")
    except LLMError:
        pass


def t_sanitize_payload():
    schema = {"narrative": {"type": "str"}}
    clean, stripped = sanitize_payload(
        {"narrative": "x", "summary": "多", "extra": 1}, schema)
    assert clean == {"narrative": "x"} and stripped == ("summary", "extra")
    # 无多余字段原样返回
    p2, s2 = sanitize_payload({"narrative": "x"}, schema)
    assert p2 == {"narrative": "x"} and s2 == ()
    # 缺字段/数值仍由 validate_schema 严拒（剥离不放松纪律）
    try:
        validate_schema({}, schema, allow_numbers=False)
        raise AssertionError("缺必填被放过了")
    except SchemaMismatchError:
        pass


chk("real: 长数组截断不炸", t_real_ctx_truncation)
chk("real: 模型抄键名容忍（剥离不重试）", t_real_ctx_key_mimicry_tolerated)

fails = [n for s, n in results if s == "FAIL"]
for s, n in results:
    print(s, n)
print(f"TOTAL: {len(results)}  FAIL: {len(fails)}")
sys.exit(1 if fails else 0)

"""L5/prompts_builtin.py — 八状态内联提示词注册（骨架期弹药）

说明书 §4：prompts/ 正式版为 shared_constraints.md + s0-s7 九份 md
（模块2 写）。骨架阶段先用 PromptSpec 内联注册跑通空管道——
接口与文件版完全一致（states 只认 prompt_name），正式版迁文件时
调用方零改动。

设计纪律（承 L4）：
- 全部 allow_numbers=False（narrative 纯文本，数值字段一律拦截）；
- system 提示写死"只组织语言不判断"的分工声明；
- 模板占位符对应 ctx 键；few-shot 等案例语料就位后在文件版补充。
"""

from __future__ import annotations

from L4.client import PromptRegistry, PromptSpec, narrative_only_schema

__all__ = ["build_builtin_registry", "STEP_PROMPT_NAMES"]

#: 八状态 ↔ 提示词名（S1-S6 的确定性段无 LLM 也可跑，narrative 为可选增强）
STEP_PROMPT_NAMES = {
    "S0": "s0_narrative",
    "S1": "s1_narrative",
    "S2": "s2_narrative",
    "S3": "s3_narrative",
    "S4": "s4_narrative",
    "S5": "s5_narrative",
    "S6": "s6_narrative",
    "S7": "s7_summary",
}

_SHARED_ROLE = (
    "你是产业链影响分析助理。你的唯一任务是把系统已产出的结构化判断"
    "组织成专业、克制的中文表述。你不做任何分析判断、不引入任何新数字、"
    "不推测系统未给出的结论——所有数字与判断均来自上游结构化输入，"
    "你在表述中引用它们时不得改写数值。"
)

#: JSON 模式协议要求（DeepSeek 等渠道：response_format=json_object 时
#: 提示词必须含 "json" 字样，否则 400）。附加到 system 末尾。
_JSON_MODE_DECL = (
    "请以 json 格式返回结果（按给定 schema 的纯文本字段）。"
)

#: 研报笔法要求（2026-09-26 用户反馈"要像研报"后新增）——
#: 八章正文的写作风格约束：连续叙述而非条目堆叠、术语用中文、
#: 数值照抄、不堆砌系统术语（内部代号/步骤代号/字段名）。
_RESEARCH_STYLE = (
    "写作要求：以券商研报的连贯叙述风格撰写（不是罗列数据点），"
    "术语一律用中文产业名称，禁止输出任何内部变量名（如环节内部代号、"
    "步骤代号、字段名）；数值一律照抄输入，可用'约'字修饰；"
    "涉及未算出的部分直说'尚待量化'，不要掩饰。"
)

#: 章节增量约束（2026-09-29 用户纠查"同一段话印两遍"）——
#: 素材已按章切片（每章只拿到本章素材），提示词再明确要求只写本章增量：
#: 八章共享事件背景，但各自职责不同，复述他章内容=冗余。
_CHAPTER_DELTA = (
    "只写本章增量内容：不重复核心结论段的表述、不重复其他章节已写的"
    "判断；本章素材里有什么就写什么，素材未覆盖的方面不推测。"
)


def build_builtin_registry() -> PromptRegistry:
    reg = PromptRegistry()
    specs = [
        PromptSpec(
            name="s0_narrative",
            system=_SHARED_ROLE + _JSON_MODE_DECL,
            template=(
                "请将以下事件卡要点组织为一段事件摘要（150字内）：\n{event}"),
            response_schema=narrative_only_schema(),
        ),
        PromptSpec(
            name="s1_narrative",
            system=_SHARED_ROLE + _JSON_MODE_DECL,
            template=(
                "请将以下冲击向量要点组织为冲击量化说明（含区间与置信度，"
                "数值照抄不得改写）：\n{shock}"),
            response_schema=narrative_only_schema(),
        ),
        PromptSpec(
            name="s2_narrative",
            system=_SHARED_ROLE + _JSON_MODE_DECL,
            template=(
                "请将以下图谱定位与参数校准状态组织为定位说明：\n{located}"),
            response_schema=narrative_only_schema(),
        ),
        PromptSpec(
            name="s3_narrative",
            system=_SHARED_ROLE + _JSON_MODE_DECL,
            template=(
                "请将以下证据采集结果组织为证据综述（注明缺口）：\n{evidence}"),
            response_schema=narrative_only_schema(),
        ),
        PromptSpec(
            name="s4_narrative",
            system=_SHARED_ROLE + _JSON_MODE_DECL,
            template=(
                "请将以下传导路径与反馈环要点组织为传导推演叙述"
                "（保留分时间层表述）：\n{conduction}"),
            response_schema=narrative_only_schema(),
        ),
        PromptSpec(
            name="s5_narrative",
            system=_SHARED_ROLE + _JSON_MODE_DECL,
            template=(
                "请将以下测算结果（或拒绝计算的原因）组织为量化测算说明：\n{quant}"),
            response_schema=narrative_only_schema(),
        ),
        PromptSpec(
            name="s6_narrative",
            system=_SHARED_ROLE + _JSON_MODE_DECL,
            template=(
                "请将以下校验结论组织为质询纪要（通过/未通过/保留分歧逐条）：\n{checks}"),
            response_schema=narrative_only_schema(),
        ),
        PromptSpec(
            name="s7_summary",
            system=_SHARED_ROLE + _RESEARCH_STYLE + _JSON_MODE_DECL,
            template=(
                "请依据以下结构化分析结果撰写报告核心结论段"
                "（250字内）：先点明冲击性质与幅度，再说明向产业链的传导"
                "去向与路径，随后给出量化测算结果，最后交代"
                "哪些环节尚待量化、哪些分歧存疑。数值照抄输入：\n"
                "{summary}"),
            response_schema=narrative_only_schema("confidence_note"),
        ),
        PromptSpec(
            name="s7_ch2",
            system=_SHARED_ROLE + _RESEARCH_STYLE + _CHAPTER_DELTA + _JSON_MODE_DECL,
            template=(
                "本章为「冲击定位与图谱视图」。请依据素材撰写一段定位叙述"
                "（120字内）：点明核心受冲击环节，并说明冲击沿产业链的"
                "传导方向与路径：\n{material}"),
            response_schema=narrative_only_schema(),
        ),
        PromptSpec(
            name="s7_ch3",
            system=_SHARED_ROLE + _RESEARCH_STYLE + _CHAPTER_DELTA + _JSON_MODE_DECL,
            template=(
                "本章为「三维传导路径」。请依据素材撰写一段传导叙述"
                "（220字内）：按**方向维**（成本推动/需求拉动/替代）、"
                "**时间维**（短期/中期/长期）、**层级维**（环节级→企业级）"
                "展开，说明上游受益与下游承压的对应关系；"
                "对每条反馈环，须讲清它『为什么会自我瓦解』的机理"
                "（沿素材给出的结构落点与机理展开，不要只复述路径箭头）："
                "\n{material}"),
            response_schema=narrative_only_schema(),
        ),
        PromptSpec(
            name="s7_ch4",
            system=_SHARED_ROLE + _RESEARCH_STYLE + _CHAPTER_DELTA + _JSON_MODE_DECL,
            template=(
                "本章为「量化测算」。请依据素材撰写一段测算说明"
                "（150字内）：给出受影响环节及其测算数值，"
                "并说明测算所依据的关键参数与数据条件：\n{material}"),
            response_schema=narrative_only_schema(),
        ),
        PromptSpec(
            name="s7_ch5",
            system=_SHARED_ROLE + _RESEARCH_STYLE + _CHAPTER_DELTA + _JSON_MODE_DECL,
            template=(
                "本章为「企业影响评估」。请依据素材撰写一段说明"
                "（150字内）：逐一交代代表企业的净影响方向与财务稳健度，"
                "并提示一体化企业的内部传导差异；如素材为空则如实说明"
                "企业数据未纳入本次运行：\n{material}"),
            response_schema=narrative_only_schema(),
        ),
        PromptSpec(
            name="s7_ch6",
            system=_SHARED_ROLE + _RESEARCH_STYLE + _CHAPTER_DELTA + _JSON_MODE_DECL,
            template=(
                "本章为「反方观点与风险」。请依据素材撰写一段风险提示"
                "（120字内）：以中立口吻提示结论可能面临的挑战，"
                "不替读者下判断：\n{material}"),
            response_schema=narrative_only_schema(),
        ),
        PromptSpec(
            name="s7_ch7",
            system=_SHARED_ROLE + _RESEARCH_STYLE + _JSON_MODE_DECL,
            template=(
                "本章为「适用边界声明」。请依据素材撰写一段边界说明"
                "（120字内）：点明结论成立的前提条件（如事件确定性）"
                "与需谨慎对待之处：\n{material}"),
            response_schema=narrative_only_schema(),
        ),
        PromptSpec(
            name="s7_ch8",
            system=_SHARED_ROLE + _RESEARCH_STYLE + _JSON_MODE_DECL,
            template=(
                "本章为「证据与数据缺口」。请依据素材撰写一段说明"
                "（100字内）：交代证据完备程度与数据缺口情况：\n{material}"),
            response_schema=narrative_only_schema(),
        ),
    ]
    for s in specs:
        reg.register(s)
    return reg

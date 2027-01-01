"""L5/ — L5 编排层（固定状态机，系统的脊柱）。

《架构详解与提升版.md》§3.7 / 说明书 §2.6：
- 顺序 S0→S7 写死，LLM 只在单步内部做语言组织（不规划步骤——可复现）；
- 每个状态统一三段式：确定性计算（Skill/Tool，无 LLM）→ 语言组织（LLM）
  → 组装 StepResult（必带 evidence_ids 与 claim_type）；
- 分布式断言（各步出口 fail-fast）+ 集中终审（S6）+ 回退预算（每步最多
  退 2 次，超限终止并如实声明"该结论未通过校验"）。

文件清单：
    base.py            Context / StepResult / Pipeline 引擎 / 回退控制 / trace
    registry.py        工具注册表（模块3 注入 mock 用；选择权在状态机不在 LLM）
    display.py         展示名解析与数字格式化（中文名/去浮点噪声；机器值不变）
    prompts_builtin.py 八状态内联 PromptSpec（骨架期弹药；正式版迁 prompts/）
    s0_event_parse.py  事件解析：事件文本 → EventCard
    s1_shock_quantify.py 冲击量化：EventCard → ShockVector（MVP 三必保之一）
    s2_chain_locate.py 图谱定位与参数校准：定位震中 + 生成 ER 待采集清单
    s3_evidence.py     证据采集：ER 清单 + 参数溯源 + 事件来源 → Evidence；
                       反方三类质询探针（锚点+文本）→ CounterView / 缺口
    s4_conduction.py   传导推演三维展开（骨架级：方向维+阻断标记）
    s5_quantify.py     量化测算：参数未校准 → 拒绝计算（铁律执法演示）
    s6_validate.py     校验与回退：六道终审（骨架级）+ 回退预算
    s7_report.py       报告生成：组装八章 Report + ReportBundle

语料接线（2026-09-28）：L5 不直接读文件——证据检索统一走 deps["corpus"]
接口（lookup / resolve 两个方法）；实现在仓库根的 ledger_corpus.py
（证据台账，真实来源）与 run_cli 的目录/演示骨架，模块1 corpus_search
就位后按同一接口替换。

案例无关性纪律（tests/test_l5_discipline.py 静态执法）：
L5 源码禁止出现任何 seg_/环/边 id 字面量——案例数据全部住在 L1 知识层，
换光伏为有色/汽车/钢铁/地产 = 换 YAML，代码零改（生产可扩展性的保证）。
"""

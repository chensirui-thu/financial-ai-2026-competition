"""L4/ — L4 模型层（LLM 的统一阀门）。

全系统所有大模型调用只许从本包进出：
- states（L5）调用姿势：llm.complete(prompt_name, ctx, schema)；
- 换模型只改 L4 配置（环境变量），其余各层零改动；
- 模块3 注入 MockLLMClient 即可零联网测试与演示（安全网：评审现场
  网络抽风，切 Mock 照样跑通 S0→S7）。

分工（《架构与分工全景说明书》§2.5）：
- 契约与最小实现（含 Mock）：模块2（本包，已交付）；
- 生产级强化（限流/并发/成本核算/更全 Mock 情景）：模块3。

生死线（写进代码层，见 client.py「数字不采信」纪律）：
LLM 只做语言组织与语义匹配——complete() 的返回结构按 prompt 的
schema 校验，narrative 类字段仅供人读；测算数字一律来自 L3 Skill，
states 不得把 LLM 返回中的任何数值写入 Context 的测算字段。
"""

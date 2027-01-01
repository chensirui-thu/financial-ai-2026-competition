"""L3/ — L3 判据层（skills：金融专业判断，纯确定性）。

全模块铁律（《架构详解与提升版.md》§3.5 / 说明书 §2.4）：
1. 纯 Python 不调 LLM——同样输入必得同样输出（可复现生死线）；
2. 数据以变量流入：案例系数走 params（运行时 require_param），
   事实数字走 Evidence（运行时入参）——本层代码与案例数据完全解耦；
3. 规则参数一律读 L1/config/thresholds.yaml（声明式外置，评委可审查），
   口径执法读 L1/ontology/glossary.yaml；
4. Skill 之间互不 import——数据接力由状态机（L5）转手
   （如 bargaining_power 的转嫁率区间 → S4 存 Context → S5 传给 pass_through）；
5. 统一返回 SkillResult 五件套：result / formula / assumptions /
   evidence_ids / confidence——evidence_ids 为空将被 L6 直接打回。

依赖纪律：只 import 标准库 / L0 / L2 / L3 内部；禁止 llm、orchestrator、states。
"""

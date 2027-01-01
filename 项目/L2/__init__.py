"""L2/ — L2 数据层（tools）。

只做 I/O 与计算原语，无业务语义：
- chain_query.py   图谱查询：读 L1/chains + L1/params，只查不判；
- quant_lib.py     数值计算原语：区间算术 / 敏感性 / 情景 / 回归 / Chow 检验；
- corpus_search.py / extractor.py / price_series.py  模块1 领走的三个接口
  （本包内目前为契约存根，实现前调用一律 NotImplementedError）。

依赖纪律（《架构详解与提升版.md》§3.4）：
- Tool 只依赖 L0 契约与标准库，禁止 import skills / orchestrator / llm；
- 返回带语义判定的结构（如 ParamRecord.status）由 L3/L5 决定如何使用，
  本层不做"该不该用"的业务判断——除了参数状态原样承运。
"""

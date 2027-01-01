# -*- coding: utf-8 -*-
"""tools.l1_intake — L1 数据充入器（构建时工具链）

一句话定位：把报告/PDF/表格里的产业事实，变成 L1 知识层里带证据链的条目。
与运行时主线（L0-L8）的分工：运行时从语料抽"事件证据"（L2/extractor），
本工具离线抽"知识库条目"（参数值/口径/阈值），是知识层的"供应侧"。

数据流（五步，LLM 只占其中一步）：
    ingest(Python)   文档 → 文本 + 页码定位
    extract(LLM)     文本 → Candidate 候选（值 + 原文串 + 摘录 + 定位）
    validate(Python) 机械五门：schema / 原文回链 / 口径命中 / 键合法 / 量纲
    adjudicate(Python) 自动分级：多源一致→校准入库；单源→按级别；
                      机器判不了 → 异常队列（人只处理这一小撮）
    apply(Python)    写回 YAML + 证据台账 + 审计日志

设计纪律：
- "不能拍脑袋"：任何数值必须能回链到原文（backlink 门是硬防线）；
- 抽取在 LLM、校验与落盘在纯 Python、例外才交人——大比例自动化，
  但每一步留痕、可复核、可撤回；
- 本包独立于 L0-L8 主线，不污染交付结构。

模块状态：
    schemas.py     ✓ 已就绪
    validate.py    ✓ 已就绪（五道门，按采集通道分档）
    adjudicate.py  ✓ 已就绪（自动分级 + vision 封顶）
    ingest.py      ✓ 已就绪（PDF/图片/OCR/页面渲染）
    apply.py       ✓ 已就绪（白名单写回 params/thresholds + 证据台账 + 审计）
    extract.py     · 规划中（LLM 抽取，文本 + vision 双通道）
    review.py      · 规划中（异常队列处理 CLI）
"""

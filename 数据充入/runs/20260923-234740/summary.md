# 本次运行摘要

- 时间：2026-09-23T23:47:40
- dry_run：False
- 自动入库：3（calibrated 3｜prior 0）
- 异常队列：4
- 拒收：1

## 写入明细（apply）
- segment:seg_silverpaste.silver_per_cell = 135（calibrated）← 深交所问询函回复_贝特利_含CPIA电池成本结构表_202603.pdf p24（B/text）、深交所问询函回复_贝特利_含CPIA电池成本结构表_202603.pdf p29（B/text）、深交所问询函回复_贝特利_含CPIA电池成本结构表_202603.pdf p29（B/text）

## 跳过（apply 保护）
- edge:seg_silverpaste->seg_cell.cost_share：现有 calibrated 值 0.32 与新值 0.272 不同——覆盖需人工确认
- edge:seg_wafer->seg_cell.cost_share：现有 calibrated 值 0.4 与新值 0.4907 不同——覆盖需人工确认

## 异常队列（待人工裁决）
- [edge:seg_silverpaste->seg_cell.cost_share] 待裁决——caliber: 口径前缀 '电池全成本口径' 未命中 glossary（可能是新口径需扩词条，或 LLM 乱写——人裁）
- [edge:seg_silverpaste->seg_cell.cost_share] 待裁决——caliber: 口径前缀 '电池全成本口径' 未命中 glossary（可能是新口径需扩词条，或 LLM 乱写——人裁）
- [edge:seg_silverpaste->seg_cell.cost_share] 待裁决——caliber: 口径前缀 '电池全成本口径' 未命中 glossary（可能是新口径需扩词条，或 LLM 乱写——人裁）
- [edge:seg_silverpaste->seg_cell.cost_share] 待裁决——caliber: 口径前缀 '电池全成本口径' 未命中 glossary（可能是新口径需扩词条，或 LLM 乱写——人裁）

## 拒收（记录原因）
- [segment:seg_silverpaste.silver_per_cell] 拒收——backlink: 数值 86.0 与摘录数字 [210.0, 201.0, 7070.0, 320320.0, 7070.0, 400650.0, 8605250.0] 不匹配（疑似换算/转录错误）

# 本次运行摘要

- 时间：2026-09-21T11:29:18
- dry_run：True
- 自动入库：2（calibrated 2｜prior 0）
- 异常队列：1
- 拒收：1

## 写入明细（apply）
- segment:seg_polysilicon.cr5 = 0.6（calibrated）← 大全能源_2025年年度报告.pdf p42（B/text）
- segment:seg_silverpaste.silver_per_cell = 4（calibrated）← 通威股份_2025年年度报告.pdf p17（B/text）

## 异常队列（待人工裁决）
- [segment:seg_polysilicon.cr5] 待裁决——caliber: 口径前缀 '公司自身市占率' 未命中 glossary（可能是新口径需扩词条，或 LLM 乱写——人裁）

## 拒收（记录原因）
- [edge:seg_industrialsilicon->seg_polysilicon.cost_share] 拒收——backlink: 数值 0.215 与摘录数字 [106223.5821, 50236358.4732, 24.0, -55.06] 不匹配（疑似换算/转录错误）

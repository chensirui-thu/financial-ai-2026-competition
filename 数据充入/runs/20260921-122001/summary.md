# 本次运行摘要

- 时间：2026-09-21T12:20:01
- dry_run：False
- 自动入库：3（calibrated 3｜prior 0）
- 异常队列：0
- 拒收：1

## 写入明细（apply）
- segment:seg_polysilicon.capacity_build_months = 3（calibrated）← 大全能源_2025年年度报告.pdf p15（B/text）
- loop:supply_backlash.capacity_release_lag_months = 12（calibrated）← 大全能源_2025年年度报告.pdf p15（B/text）
- segment:seg_polysilicon.cr5 = 0.6（calibrated）← 大全能源_2025年年度报告.pdf p42（B/text）

## 异常队列（待人工裁决）

## 拒收（记录原因）
- [edge:seg_industrialsilicon->seg_polysilicon.cost_share] 拒收——backlink: 数值 0.215 与摘录数字 [106223.5821, 50236358.4732, 24.0, -55.06] 不匹配（疑似换算/转录错误）

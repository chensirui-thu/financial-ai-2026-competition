# 本次运行摘要

- 时间：2026-09-22T18:04:35
- dry_run：False
- 自动入库：2（calibrated 2｜prior 0）
- 异常队列：1
- 拒收：1

## 写入明细（apply）

## 跳过（apply 保护）
- loop:supply_backlash.capacity_release_lag_months：现有 calibrated 值 12 与新值 19.0 不同——覆盖需人工确认
- edge:seg_industrialsilicon->seg_polysilicon.cost_share：现有 calibrated 值 0.2 与新值 0.5116 不同——覆盖需人工确认

## 异常队列（待人工裁决）
- [edge:seg_industrialsilicon->seg_polysilicon.pass_through] 待裁决——range: pass_through=2.0882 超出 sanity 区间 [0.0, 1.0]（常见原因：百分数写法 vs 小数制）

## 拒收（记录原因）
- [edge:seg_industrialsilicon->seg_polysilicon.cost_share] 拒收——backlink: 摘录未在原文中出现（疑似编造）: '图 14：多晶硅生产成本构成（单位：%）……电力, 34% 金属硅, 35% 蒸'...

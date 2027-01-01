# 本次运行摘要

- 时间：2026-09-26T09:26:17
- dry_run：False
- 自动入库：2（calibrated 2｜prior 0）
- 异常队列：2
- 拒收：0

## 写入明细（apply）
- segment:seg_station.demand_price_elasticity = -2（calibrated）← 国联期货_多晶硅专题_反内卷2.0供需矛盾边际演化与定价重构_20260910.pdf p11（B/text）
- loop:demand_backlash.trigger_price_rise_threshold = 0.05（calibrated）← 国联期货_多晶硅专题_反内卷2.0供需矛盾边际演化与定价重构_20260910.pdf p11（B/text）

## 异常队列（待人工裁决）
- [edge:seg_module->seg_station.pass_through] 待裁决——range: pass_through=-2.0 超出 sanity 区间 [0.0, 1.0]（常见原因：百分数写法 vs 小数制）
- [edge:seg_module->seg_station.pass_through] 待裁决——range: pass_through=-4.0 超出 sanity 区间 [0.0, 1.0]（常见原因：百分数写法 vs 小数制）

## 拒收（记录原因）

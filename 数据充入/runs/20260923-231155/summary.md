# 本次运行摘要

- 时间：2026-09-23T23:11:55
- dry_run：False
- 自动入库：3（calibrated 3｜prior 0）
- 异常队列：1
- 拒收：2

## 写入明细（apply）
- edge:seg_module->seg_station.pass_through = 0.07（calibrated）← 国联期货_2026年光伏产业链年度报告_20251224.pdf p23（B/text）
- segment:seg_wafer.cr5 = 0.9（calibrated）← 国金证券_2026年光伏中期策略_产业持续磨底_20260728.pdf p29（B/text）

## 跳过（apply 保护）
- segment:seg_cell.cr5：现有 calibrated 值 0.67 与新值 0.59 不同——覆盖需人工确认

## 异常队列（待人工裁决）
- [loop:demand_backlash.trigger_price_rise_threshold] 待裁决——caliber: 口径前缀 '涨幅口径' 未命中 glossary（可能是新口径需扩词条，或 LLM 乱写——人裁）

## 拒收（记录原因）
- [segment:seg_cell.cr5] 拒收——backlink: 摘录未在原文中出现（疑似编造）: '通威 22.0 130.0 1.4 153.4 0.0 130.0 1.4 13'...
- [segment:seg_module.cr5] 拒收——backlink: 摘录未在原文中出现（疑似编造）: '隆基 11% 晶澳 9% 天合 9% 晶科 13% 通威 9% 其他 50%（图'...；caliber: 口径前缀 '出货量/竞争格局份额口径' 未命中 glossary（可能是新口径需扩词条，或 LLM 乱写——人裁）

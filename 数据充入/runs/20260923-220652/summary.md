# 本次运行摘要

- 时间：2026-09-23T22:06:52
- dry_run：False
- 自动入库：2（calibrated 2｜prior 0）
- 异常队列：12
- 拒收：1

## 写入明细（apply）

## 跳过（apply 保护）
- edge:seg_wafer->seg_cell.cost_share：现有 calibrated 值 0.5 与新值 0.4 不同——覆盖需人工确认
- edge:seg_silverpaste->seg_cell.cost_share：现有 calibrated 值 0.25 与新值 0.5333 不同——覆盖需人工确认

## 异常队列（待人工裁决）
- [edge:seg_polysilicon->seg_wafer.pass_through] 待裁决——range: pass_through=-0.0417 超出 sanity 区间 [0.0, 1.0]（常见原因：百分数写法 vs 小数制）
- [edge:seg_cell->seg_module.pass_through] 待裁决——caliber: 口径前缀 '月环比' 未命中 glossary（可能是新口径需扩词条，或 LLM 乱写——人裁）；range: pass_through=-0.0286 超出 sanity 区间 [0.0, 1.0]（常见原因：百分数写法 vs 小数制）
- [edge:seg_cell->seg_module.pass_through] 待裁决——caliber: 口径前缀 '月环比' 未命中 glossary（可能是新口径需扩词条，或 LLM 乱写——人裁）；range: pass_through=-0.0118 超出 sanity 区间 [0.0, 1.0]（常见原因：百分数写法 vs 小数制）
- [edge:seg_industrialsilicon->seg_polysilicon.cost_share] 待裁决——caliber: 口径前缀 '制造成本口径' 未命中 glossary（可能是新口径需扩词条，或 LLM 乱写——人裁）
- [edge:seg_polysilicon->seg_wafer.cost_share] 待裁决——caliber: 口径前缀 '制造成本口径' 未命中 glossary（可能是新口径需扩词条，或 LLM 乱写——人裁）
- [edge:seg_wafer->seg_cell.cost_share] 待裁决——caliber: 口径前缀 '制造成本口径' 未命中 glossary（可能是新口径需扩词条，或 LLM 乱写——人裁）
- [edge:seg_cell->seg_module.cost_share] 待裁决——caliber: 口径前缀 '制造成本口径' 未命中 glossary（可能是新口径需扩词条，或 LLM 乱写——人裁）
- [edge:seg_glass->seg_module.cost_share] 待裁决——caliber: 口径前缀 '制造成本口径' 未命中 glossary（可能是新口径需扩词条，或 LLM 乱写——人裁）
- [edge:seg_encapsulant->seg_module.cost_share] 待裁决——caliber: 口径前缀 '制造成本口径' 未命中 glossary（可能是新口径需扩词条，或 LLM 乱写——人裁）
- [edge:seg_backsheet->seg_module.cost_share] 待裁决——caliber: 口径前缀 '制造成本口径' 未命中 glossary（可能是新口径需扩词条，或 LLM 乱写——人裁）
- [edge:seg_frame->seg_module.cost_share] 待裁决——caliber: 口径前缀 '制造成本口径' 未命中 glossary（可能是新口径需扩词条，或 LLM 乱写——人裁）
- [edge:seg_silverpaste->seg_cell.cost_share] 待裁决——caliber: 口径前缀 '制造成本口径' 未命中 glossary（可能是新口径需扩词条，或 LLM 乱写——人裁）

## 拒收（记录原因）
- [edge:seg_polysilicon->seg_wafer.cost_share] 拒收——backlink: 摘录未在原文中出现（疑似编造）: '硅料（元/片）0.46 拉棒环节（元/片）0.72 切片环节（元/片）0.33 '...

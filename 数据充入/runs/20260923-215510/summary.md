# 本次运行摘要

- 时间：2026-09-23T21:55:10
- dry_run：False
- 自动入库：1（calibrated 1｜prior 0）
- 异常队列：4
- 拒收：0

## 写入明细（apply）
- edge:seg_silverpaste->seg_cell.cost_share = 0.25（calibrated）← 川财证券_光伏原材料系列专题_多晶硅贡献工业硅核心增量.pdf p6（B/text）

## 异常队列（待人工裁决）
- [segment:seg_polysilicon.cr5] 待裁决——range: cr5=150.14 超出 sanity 区间 [0.0, 1.0]（常见原因：百分数写法 vs 小数制）；unit: 单位混用：原文单位为 '万吨'，但该参数口径要求 小数制占比（0-1）——单位不同不可直接充入（如需换算须人工确认）
- [segment:seg_polysilicon.cr5] 待裁决——range: cr5=150.0 超出 sanity 区间 [0.0, 1.0]（常见原因：百分数写法 vs 小数制）；unit: 单位混用：原文单位为 '万吨'，但该参数口径要求 小数制占比（0-1）——单位不同不可直接充入（如需换算须人工确认）
- [edge:seg_wafer->seg_cell.cost_share] 待裁决——caliber: 口径前缀 '电池成本口径' 未命中 glossary（可能是新口径需扩词条，或 LLM 乱写——人裁）
- [edge:seg_wafer->seg_cell.cost_share] 待裁决——caliber: 口径前缀 '电池成本口径' 未命中 glossary（可能是新口径需扩词条，或 LLM 乱写——人裁）

## 拒收（记录原因）

# 本次运行摘要

- 时间：2026-09-23T21:59:17
- dry_run：False
- 自动入库：4（calibrated 4｜prior 0）
- 异常队列：4
- 拒收：10

## 写入明细（apply）

## 跳过（apply 保护）
- edge:seg_industrialsilicon->seg_polysilicon.cost_share：口径不一致：现有 '营业成本口径' vs 候选 '完全成本口径'—— caliber 不自动改，转人工复核
- segment:seg_wafer.cr5：现有 calibrated 值 0.9 与新值 0.6331 不同——覆盖需人工确认
- segment:seg_cell.cr5：现有 calibrated 值 0.67 与新值 0.4643 不同——覆盖需人工确认
- segment:seg_module.cr5：现有 calibrated 值 0.8 与新值 0.5918 不同——覆盖需人工确认

## 异常队列（待人工裁决）
- [segment:seg_polysilicon.cr5] 待裁决——caliber: 口径前缀 '国内产量CR5' 未命中 glossary（可能是新口径需扩词条，或 LLM 乱写——人裁）
- [segment:seg_wafer.cr5] 待裁决——caliber: 口径前缀 '国内产量CR5' 未命中 glossary（可能是新口径需扩词条，或 LLM 乱写——人裁）
- [segment:seg_cell.cr5] 待裁决——caliber: 口径前缀 '国内产量CR5' 未命中 glossary（可能是新口径需扩词条，或 LLM 乱写——人裁）
- [segment:seg_module.cr5] 待裁决——caliber: 口径前缀 '国内产量CR5' 未命中 glossary（可能是新口径需扩词条，或 LLM 乱写——人裁）

## 拒收（记录原因）
- [edge:seg_industrialsilicon->seg_polysilicon.cost_share] 拒收——backlink: 摘录未在原文中出现（疑似编造）: '成本拆分 金属硅 12.8 …… 完全成本 44.86'...
- [edge:seg_polysilicon->seg_wafer.cost_share] 拒收——backlink: 摘录未在原文中出现（疑似编造）: '硅料成本 0.54 …… 完全成本 1.37'...
- [edge:seg_wafer->seg_cell.cost_share] 拒收——backlink: 摘录未在原文中出现（疑似编造）: '硅片成本 0.14 …… 完全成本 0.31'...
- [edge:seg_cell->seg_module.cost_share] 拒收——backlink: 摘录未在原文中出现（疑似编造）: '电池成本 0.269 …… 完全成本 0.63'...
- [edge:seg_quartzsand->seg_wafer.cost_share] 拒收——backlink: 摘录未在原文中出现（疑似编造）: '坩埚 0.09 …… 完全成本 1.37'...
- [edge:seg_glass->seg_module.cost_share] 拒收——backlink: 摘录未在原文中出现（疑似编造）: '玻璃 0.106 …… 完全成本 0.63'...
- [edge:seg_encapsulant->seg_module.cost_share] 拒收——backlink: 摘录未在原文中出现（疑似编造）: '胶膜 0.046 …… 完全成本 0.63'...
- [edge:seg_frame->seg_module.cost_share] 拒收——backlink: 摘录未在原文中出现（疑似编造）: '边框 0.091 …… 完全成本 0.63'...
- [edge:seg_silverpaste->seg_cell.cost_share] 拒收——backlink: 摘录未在原文中出现（疑似编造）: '银浆 0.05 …… 完全成本 0.31'...
- [segment:seg_polysilicon.cr5] 拒收——backlink: 数值 0.8561 与摘录数字 [585.61] 不匹配（疑似换算/转录错误）

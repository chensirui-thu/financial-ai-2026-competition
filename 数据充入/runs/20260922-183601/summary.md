# 本次运行摘要

- 时间：2026-09-22T18:36:01
- dry_run：False
- 自动入库：5（calibrated 5｜prior 0）
- 异常队列：11
- 拒收：2

## 写入明细（apply）
- segment:seg_wafer.cr5 = 0.3701（calibrated）← 东海证券_光伏行业研究框架专题报告_春光不远静待回暖_20241112.pdf p23（B/text）
- edge:seg_polysilicon->seg_wafer.cost_share = 0.82（calibrated）← 华泰期货_企业使用多晶硅参与套期保值可行性分析_20240613.pdf p4（B/text）
- loop:supply_backlash.capacity_release_lag_months = 12（calibrated）← 国联期货_多晶硅上市前瞻二_供应格局与成本分析_20240903.pdf p25（B/text）
- segment:seg_polysilicon.capacity_build_months = 3（calibrated）← 国联期货_多晶硅上市前瞻二_供应格局与成本分析_20240903.pdf p25（B/text）

## 跳过（apply 保护）
- segment:seg_polysilicon.cr5：现有 calibrated 值 0.6 与新值 0.878 不同——覆盖需人工确认

## 异常队列（待人工裁决）
- [segment:seg_polysilicon.cr5] 待裁决——caliber: 口径前缀 '国内产量CR5' 未命中 glossary（可能是新口径需扩词条，或 LLM 乱写——人裁）
- [segment:seg_wafer.cr5] 待裁决——caliber: 口径前缀 '国内产量CR5' 未命中 glossary（可能是新口径需扩词条，或 LLM 乱写——人裁）
- [segment:seg_cell.cr5] 待裁决——caliber: 口径前缀 '国内产量CR5' 未命中 glossary（可能是新口径需扩词条，或 LLM 乱写——人裁）
- [segment:seg_module.cr5] 待裁决——caliber: 口径前缀 '国内产量CR5' 未命中 glossary（可能是新口径需扩词条，或 LLM 乱写——人裁）
- [edge:seg_industrialsilicon->seg_polysilicon.cost_share] 待裁决——caliber: 口径前缀 '硅料完全成本口径' 未命中 glossary（可能是新口径需扩词条，或 LLM 乱写——人裁）
- [edge:seg_industrialsilicon->seg_polysilicon.cost_share] 4 个可信来源冲突（离散 55.3%，超 30% 上限）：华泰期货_企业使用多晶硅参与套期保值可行性分析_20240613.pdf p13(B)=0.38、华泰期货_多晶硅生产技术及成本分析_20240418.pdf p11(B)=0.39、华泰期货_能耗新规下的多晶硅成本分化与产能出清预测_20260914.pdf p3(B)=0.2、国联期货_多晶硅上市前瞻二_供应格局与成本分析_20240903.pdf p21(B)=0.32、国联期货_多晶硅上市前瞻二_供应格局与成本分析_20240903.pdf p21(B)=0.41
- [edge:seg_industrialsilicon->seg_polysilicon.cost_share] 待裁决——caliber: 口径前缀 '不含电费成本估算口径' 未命中 glossary（可能是新口径需扩词条，或 LLM 乱写——人裁）
- [edge:seg_silverpaste->seg_cell.cost_share] 待裁决——caliber: 口径前缀 '银浆占电池生产成本比重' 未命中 glossary（可能是新口径需扩词条，或 LLM 乱写——人裁）
- [edge:seg_silverpaste->seg_cell.cost_share] 待裁决——caliber: 口径前缀 '银浆占电池生产成本比重' 未命中 glossary（可能是新口径需扩词条，或 LLM 乱写——人裁）
- [edge:seg_wafer->seg_cell.cost_share] 待裁决——caliber: 口径前缀 '硅片成本占电池生产成本比重' 未命中 glossary（可能是新口径需扩词条，或 LLM 乱写——人裁）
- [edge:seg_wafer->seg_cell.cost_share] 待裁决——caliber: 口径前缀 '硅片成本占电池生产成本比重' 未命中 glossary（可能是新口径需扩词条，或 LLM 乱写——人裁）

## 拒收（记录原因）
- [edge:seg_polysilicon->seg_wafer.cost_share] 拒收——backlink: 摘录未在原文中出现（疑似编造）: '硅片生产成本拆分（不含税）\n硅料（元/片）\n0.46\n拉棒环节（元/片）\n0.7'...
- [edge:seg_industrialsilicon->seg_polysilicon.cost_share] 拒收——backlink: 数值 0.285 与摘录数字 [14.328, 50.0] 不匹配（疑似换算/转录错误）

# 数据修正记录 · 2026-09-21

## 撤回：segment:seg_silverpaste.silver_per_cell

- **原写入值**：4（calibrated，E002）—— 来源：通威股份_2025年年度报告.pdf p17
- **撤回原因**：原文为"银耗降至 **4mg/W** 以下"（每瓦口径）；
  参数口径要求 **mg/片**（每片电池银浆耗量）。一片电池约 5-6W，
  两者相差约 5 倍——单位混用，直接充入会严重低估银耗。
- **处置**：回退为 value: null / status: uncalibrated / evidence_ids: [] / as_of: null
- **备份**：runs/backups/correction-20260921-silver/pv.yaml
- **后续**：待找到 mg/片 口径数据（或明确 W/片 换算依据经人工确认）后再充入。
- **系统加固**：validate 新增「unit 门」——按参数名核对原文单位与口径要求，
  mg/W 类混用直接拦下（进异常队列，不自动入库）；extract 提示词同步要求
  输出原文单位并明确"单位与口径不一致的数字宁可不输出"。

"""L7/ — L7 输出层（报告渲染与归档）。

renderer.py（骨架版，模块4 可强化）：
- ReportBundle → report.md（八章 Markdown，三标前缀 + [E001] 证据锚点）；
- ReportBundle → bundle.json（完整结构化快照——模块4 渲染 PDF/图表/视频
  的唯一数据源）；
- 运行摘要行（控制台）。

run_cli.py 在仓库根目录（不在本包）：命令行入口，装配 deps →
构造 EventCard → 跑 Pipeline → 调本层落盘。

纪律：渲染层零业务判断——只把结构翻译成文本；三标/证据引用/缺口
清单全部来自 L0 结构字段，不是渲染时人肉补的。
"""

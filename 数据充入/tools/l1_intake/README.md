# L1 数据充入器（数据充入/tools/l1_intake）

> 把报告 / PDF / 表格 / 图片里的产业事实，变成 L1 知识层里**带证据链**的条目。
> 独立构建时工具链，不进 L0-L8 运行时主线，不污染交付结构。

## 1. 为什么要有它

- **痛点**：`L1/params/pv.yaml` 29 条参数全 null，S5 遇未校准参数拒绝计算
  —— 真报告出不来。而手工从多份年报/研报里找数、抄数、核对口径，
  费力且易错；
- **原则**：**大比例自动化**。LLM 抽取、机器校验、机器分级、自动入库；
  人的正式岗位只有两个：**① 事前定规则**（本工具的策略参数）；
  **② 事后裁例外**（只处理异常队列——预计占比很小）；
- **底线**：**"不能拍脑袋"** —— 每个数值必须能回链到原文
  （摘录 + 页码 + 快照哈希），回链失败 = 疑似幻觉 = 直接拒收。

## 2. 数据流（五步，LLM 只占其中一步）

```
ingest(Python) → extract(LLM) → validate(Python) → adjudicate(Python) → apply(Python)
文本+渲染图      候选(文本/看图)   五道机械门         自动分级/异常队列       写回YAML+证据台账+审计
```

| 步骤 | 执行者 | 职责 | 状态 |
|---|---|---|---|
| ingest  | Python | PDF/图片 → 文本 + 页码 + **页面渲染图**（text/ocr/vision 三通道） | **已实现** |
| extract | **LLM** | 目标驱动抽取（29 条 params 及其 method 进提示词）；文本 + vision 双通道；关键词预筛控成本 | **已实现** |
| validate | Python | 七道门：schema/回链/推算/口径/键/量纲/单位（按通道分档） | **已实现** |
| adjudicate | Python | 多源交叉 + 自动分级 + 异常队列 + vision 封顶 | **已实现** |
| apply | Python | YAML 定点写回（**白名单：仅 params / thresholds**）+ 证据台账（E 号）+ 审计日志 | **已实现** |

## 3. 七道门（全部纯 Python，可单测可复现）

| 门 | 检查 | 不过的后果 |
|---|---|---|
| schema | 必填字段 / 证据链 / 级别值域 A-B-C / 置信度区间 | 拒收 |
| **backlink** | ① 摘录 ∈ 原文 ② 数值串 ∈ 原文（推算候选改查原料逐个回链）③ value ↔ 摘录数字等价（允许 ÷/×100 换算，容差 0.5%；支持中文数字"两成/百分之三十"）；vision 无文本参照时 SKIP | text 通道拒收；ocr/vision 失败 → 异常队列 |
| **derivation** | 推算候选：Python 独立复算算式（只允许数字 + - * / 括号），与 value 比对（容差 0.5%）| 算错/坏算式 → 拒收 |
| caliber | 口径前缀（第一个括号前）必须命中 glossary term / aliases / `not_applicable` | 异常队列（可能新口径需扩词条） |
| key | target_key 拼键合法（edge:/segment:/loop:）且条目已存在于 params | 拒收（先建条目再充入） |
| range | 按 param_name 的 sanity 区间（防负数比率、百分数写法混入） | 异常队列（人一眼裁决） |
| **unit** | 按参数名核对原文单位与口径要求（如银耗 mg/W ≠ mg/片；万吨 ≠ 占比）| 异常队列（单位混用需人工确认） |

三态：PASS / FAIL / **SKIP**（无规则可查，如实标注，不静默放水）。

**数字纪律修订（2026-09-21）**：原"LLM 只抄录不计算"放宽为
**允许简易推算**（扣减/加总/求占比这类一步四则运算）——因为实际研报里
常出现"总成本扣除某项后 = 目标值"的情形，一刀切会漏数据。放开方式：

- LLM 推算时必须给 **算式 derivation**（小数制，只允许 `+ - * /` 与括号）
  与 **原料 derivation_inputs**（原文数字串，逐个必须在原文出现）；
- Python 侧双保险：**derivation 门**独立复算（算错即拒收）+
  **backlink 门**原料逐个回链（原料编造即拒收）；
- 审计日志（applied_log.jsonl）记录算式与原料，推算值可随时复核；
- 直接抄录候选不受影响（derivation 门 SKIP）。

## 3.5 多模态输入（text / ocr / vision 三通道）

| 输入形态 | 通道 kind | 处理路径 | 回链与分级 |
|---|---|---|---|
| PDF 有文本层 | text | pymupdf 逐页提取 | 三级严格回链；失败 → **拒收** |
| 扫描件 / 图片 | ocr | 渲染 PNG → 本地 rapidocr | OCR 文本即原文；失败 → 异常队列（OCR 噪声嫌疑） |
| 截图 / 复杂图表 | vision | 渲染 PNG → 多模态模型（L4 `images=` 参数）直读 | 有文本参照 → 交叉验证；**无参照 → 分级封顶 prior** |

- **图像锚点制度**：vision 候选必带 `render_path`（页面渲染 PNG）——复核时直接看图核数；
- **渲染策略**：`ingest_pdf(render="auto")` 只渲染扫描页；含图/表的 PDF 用 `"all"` 或页号列表；
- **纪律不变式**：text 通道幻觉照旧拒收；多模态通道的失败一律降级"人裁"，绝不升格"放行"。

## 4. 自动分级规则（“自动优先，人只接例外”）

| 场景 | 去向 | 说明 |
|---|---|---|
| 全门通过 + 可信来源（A/B 级）≥2 个且离散 ≤ 30% | **自动入库 · calibrated** | 取中位数；离散度与全部来源写入 note 留痕 |
| 全门通过 + 可信来源恰 1 个（A/B 级） | **自动入库 · calibrated** | 公告/年报/官方统计具审计性质，可单源直录 |
| 全门通过 + 仅 C 级来源（研报/媒体） | **自动入库 · prior_uncalibrated** | 标记"来源偏弱待补硬证据"；值照常进测算（标记不拦路，2026-09-25 起） |
| 可信来源冲突（离散 > 30%） | **异常队列** | 各来源值并列待裁 |
| 口径未命中 / 量纲越界 | **异常队列** | 可能新口径或单位写法差异 |
| 回链失败 / schema 残缺 / 键不存在 | **拒收** | 不给翻案；记录原因供改善提取 |

阈值全部外置在 `AdjudicationPolicy`（`spread_max` 等），改动即规则变更——留痕纪律同 config 阈值。

## 4.5 写回白名单（硬约束）与安全链

**本工具只允许修改两个文件**（代码级执法 `apply.check_writable()`，不靠自觉）：

| 允许写 | 内容 |
|---|---|
| `L1/params/<chain>.yaml` | 参数五件套（value / status / evidence_ids / as_of 四行定点替换） |
| `L1/config/thresholds.yaml` | 阈值条目（value / basis / evidence_ids） |

`L1/chains/` 与 `L1/ontology/glossary.yaml` **一律拒绝写入**——拓扑与口径是
"公共语言"，冻结；变更必须走人工评审。

安全链（每次写回自动执行）：
1. 白名单检查 → 2. 口径一致性 + 已校准覆盖保护（不一致 / 新值不同 →
转人工，不自动改 caliber、不覆盖）→ 3. 写前备份（`runs/backups/<run_id>/`）
→ 4. 定点行级替换（注释一字不丢）→ 5. 写后重载校验（L2 ChainQuery
全量加载，失败**自动回滚**）→ 6. 证据台账（E 号）+ 审计日志（改前/改后/来源）。

## 5. 与主链的接口

- **运行时 vs 构建时**：L2/extractor 是运行时从语料抽事件证据；本工具**离线**抽知识库条目，
  复用其提取纪律（页码锚点 / 原文摘录 / 抽不到不编造）；
- **需求侧（v2）**：消费 S2 参数完备性检查生成的 ER 单（按 params.method 生成"缺什么数据"），
  充入器成为主链的供应侧；当前第一期直接按 params 的 method 指引做；
- **证据台账（apply 阶段落地）**：每条入库值的证据（file/sha256/page/quote/level）注册到
  `evidence_ledger.csv` 并分配 E 号（E001 起）→ YAML `evidence_ids` 引用；
  未来 `L1/corpus/index.csv` 建立后迁入（结构对齐，模块1 接管）。

## 6. 使用（在 数据充入 目录下）

```bat
:: —— 双击流（不用命令行）——
设置密钥.bat        :: 第一次用：粘贴密钥保存（一次即可）
预演.bat            :: 第一次用：完整跑一遍但不改任何文件
一键充入.bat        :: 日常：处理 inbox 全部文件（正式写回）

:: —— 命令行流（CMD，在 数据充入 目录下）——
l1 run           :: 正式充入（解析→抽取→校验→分级→写回）
l1 run --dry-run :: 预演：不写回
l1 run --model deepseek-v4.1 --base-url https://api.deepseek.com   :: 临时换模型/渠道
l1 run --api-key sk-...   :: 临时换密钥（本次有效；长期用 setx 设环境变量）
l1 run --max-tokens 16384 :: 输出预算（默认 16384；推理模型思考也吃预算，调小会空响应）
l1 status        :: 参数覆盖率
l1 review        :: 异常清单（只读）
l1 review -i     :: 异常逐条裁决（y/数值/n/s/q → 自动写回，带留痕）
l1 fill "KEY" VAL :: 人工填报（--evidence-file/--quote 给证据；无证据强制 prior）
                 :: ⚠️ CMD 下 KEY 必须加双引号——"->" 的 > 会被当成重定向符
:: l1.bat 是短入口（可扩展：以后加子命令/参数都在同一入口）；
:: 等效完整写法： ..\venv\Scripts\python.exe -m tools.l1_intake.cli <子命令>
```

**首次使用（3 步）**：
1. 双击 `设置密钥.bat`，粘贴密钥（sk- 开头）保存——只需一次；
2. 双击 `预演.bat` 完整跑一遍（约 10-20 分钟，仅首次），看候选与分级结果；
3. 确认后双击 `一键充入.bat` 正式写回（备份 / 回滚 / 审计自动执行）。
   只验证管道可加 `--mock`（不联网、不产内容）。

**库调用（开发用）**：

```python
from L2.chain_query import ChainQuery
from tools.l1_intake.extract import build_targets, extract_document, register_extract_prompt
from tools.l1_intake.validate import load_glossary_allowset, validate_candidate
from tools.l1_intake.adjudicate import adjudicate
from tools.l1_intake.apply import apply_verdicts

cq = ChainQuery("项目/L1")
targets = build_targets(cq)                      # 29 条目标（params 驱动）
# pages = ingest_pdf("年报.pdf");  extract_document(pages, llm, ...) → 候选
report = validate_candidate(cand, page_text="...", cq=cq, allowset=allow)
verdicts = adjudicate([report, ...])             # → 裁决清单
res = apply_verdicts(verdicts, l1_root="项目/L1", chain_id="pv",
                     runs_dir="数据充入/runs")   # → 白名单内自动写回
```

## 7. 目录

```
tools/l1_intake/
├── README.md        本文件
├── __init__.py
├── schemas.py       Candidate / SourceRef / ValidationReport / Verdict
├── validate.py      五道门 + 口径白名单加载 + 文本归一化
├── adjudicate.py    自动分级裁决（AdjudicationPolicy 可调）
├── ingest.py        ✓ PDF/图片 → 带页码文本 + 页面渲染（含本地 OCR 通道）
├── extract.py       ✓ LLM 抽取（目标驱动 / 关键词预筛 / 文本 + vision 双通道）
├── apply.py         ✓ YAML 定点写回（params/thresholds 白名单）+ E 号台账 + 审计日志
├── cli.py           ✓ 命令行入口（run / status / review / fill）
└── review.py        · 规划中：裁决界面独立模块（当前 review --interactive 在 cli.py）
```

## 4.6 人工通道（异常裁决 / 人工填报）

人的两个正式岗位：**事前定规则**（params 的 method / config 阈值）、
**事后裁决异常队列**（机器判不了的少数）。人工通道不手改 YAML——
走 `apply_manual_value`（与自动写回共用安全链）：

- 白名单 / 备份 / 重载校验 / 审计日志（`runs/manual/manual_log.jsonl`）一样不少；
- 有证据（file+quote）→ 可标 `calibrated` 并登记 E 号；
  无证据 → **强制 `prior_uncalibrated`**（纪律：要么有证据要么是 null/prior）；
- 覆盖已 calibrated 值：允许（人的决定），但审计记 `overrode_calibrated`。

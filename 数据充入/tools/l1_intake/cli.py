# -*- coding: utf-8 -*-
"""tools/l1_intake/cli.py — 命令行入口：inbox 一键充入

用法（在 数据充入 目录下）：

    ..\\venv\\Scripts\\python.exe -m tools.l1_intake.cli run            # 处理 inbox 全部文件
    ..\\venv\\Scripts\\python.exe -m tools.l1_intake.cli run --dry-run   # 预演（不写回）
    ..\\venv\\Scripts\\python.exe -m tools.l1_intake.cli run --mock      # Mock 管道演示（不联网）
    ..\\venv\\Scripts\\python.exe -m tools.l1_intake.cli status          # 参数覆盖率
    ..\\venv\\Scripts\\python.exe -m tools.l1_intake.cli review          # 看最近一次异常队列

run 选项：
    --mock         用 Mock LLM 跑管道（不联网；输出仅供流程验证）
    --vision       启用视觉通道（无文本层页 → 渲染图直读）
    --dry-run      预演：不写回 YAML，只演算并打印摘要
    --level X      来源级别 A/B/C（默认 B＝定期报告）
    --as-of DATE   数据时点（默认按文件名年份推 YYYY-12-31）
    --limit N      每份文档最多抽取 N 页（控制 token 成本）
    --no-prescreen 关闭关键词预筛（全部页送抽取，贵）

流程：inbox → 快照归档 → ingest 解析 → extract 抽取(LLM) → validate 五门
     → adjudicate 分级 → apply 写回（白名单内）→ 摘要/异常清单落盘 runs/。
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
from datetime import datetime

# ---- 路径注入（数据充入 与 项目 平级；向上找 项目/ 兼容整体迁移）----
_HERE = os.path.dirname(os.path.abspath(__file__))           # .../数据充入/tools/l1_intake
_DATA_ROOT = os.path.dirname(os.path.dirname(_HERE))         # .../数据充入


def _find_project_dir(start: str) -> str:
    d = os.path.abspath(start)
    for _ in range(4):
        cand = os.path.join(d, "项目")
        if os.path.isdir(cand):
            return cand
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    raise RuntimeError(
        "找不到 项目/ 目录（L0-L8 主线）——请确认 数据充入 与 项目 平级。"
    )


_PROJECT = _find_project_dir(_DATA_ROOT)
for _p in (_DATA_ROOT, _PROJECT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from L2.chain_query import ChainQuery  # noqa: E402
from L4.client import (  # noqa: E402
    LLMConfig,
    MockLLMClient,
    OpenAICompatClient,
    PromptRegistry,
)
from tools.l1_intake.adjudicate import adjudicate, group_by_action  # noqa: E402
from tools.l1_intake.apply import apply_manual_value, apply_verdicts  # noqa: E402
from tools.l1_intake.extract import (  # noqa: E402
    build_targets,
    extract_document,
    register_extract_prompt,
)
from tools.l1_intake.ingest import (  # noqa: E402
    ingest_image,
    ingest_pdf,
    sha256_of,
)
from tools.l1_intake.schemas import SourceRef  # noqa: E402
from tools.l1_intake.validate import (  # noqa: E402
    DEFAULT_RANGES,
    load_glossary_allowset,
    validate_candidate,
)


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------

def _guess_as_of(fn: str) -> str:
    m = re.search(r"(20\d{2})", fn)
    year = int(m.group(1)) if m else datetime.now().year - 1
    return f"{year}-12-31"


def _build_llm(args):
    """构建 LLM 客户端。

    配置优先级（高 → 低）：命令行参数 > 环境变量 > 内置默认。
        --model / --base-url / --api-key / --max-tokens 每次运行可临时覆盖；
        不传时读环境变量 LLM_MODEL / LLM_BASE_URL / DEEPSEEK_API_KEY。
    密钥纪律：--api-key 仅用于临时演示（会留在命令历史里）；长期使用
    请用 setx 写环境变量（源码与文件零密钥）。

    输出预算说明（2026-09-22 修）：deepseek-flash 是**推理模型**——
    先产出 reasoning（思考）再产出正文；默认 2048 预算会被思考吃光，
    正文为空 → 整批"抽取失败"。本层默认提到 16384（实测：复杂页
    思考约 7k tokens 且贴近 8192 上限，16384 留足余量；简单页思考仅数百）。
    """
    registry = PromptRegistry()
    register_extract_prompt(registry)
    if args.mock:
        # Mock 返回空候选数组：只验证管道联通（不产内容）
        return MockLLMClient(
            registry, responses={"intake_extract": {"candidates": []}})

    overrides = {}
    if getattr(args, "model", None):
        overrides["model"] = args.model
    if getattr(args, "base_url", None):
        overrides["base_url"] = args.base_url
    if getattr(args, "api_key", None):
        overrides["api_key"] = args.api_key
    overrides["max_output_tokens"] = getattr(args, "max_tokens", None) or 16384
    cfg = LLMConfig.from_env(**overrides)
    try:
        cfg.resolve_key()
    except Exception:  # noqa: BLE001
        print("[X] 未检测到 API 密钥。三种设置方式：")
        print("    1) 一次设好（推荐）：setx DEEPSEEK_API_KEY \"sk-...\"")
        print("    2) 本次临时：  l1 run --api-key sk-...")
        print("    3) 双击：数据充入\\设置密钥.bat")
        print("    只验证管道可加： --mock")
        raise SystemExit(2)
    safe = cfg.safe_repr()
    print(f"模型：{safe['model']}（{safe['base_url']}，密钥 {safe['api_key']}）"
          f"｜输出预算 {cfg.max_output_tokens} tokens")
    return OpenAICompatClient(cfg, registry)


def _write_outputs(run_dir: str, verdicts, apply_res) -> None:
    os.makedirs(run_dir, exist_ok=True)
    by = group_by_action(verdicts)
    n_cal = len(by.get("auto_calibrated", []))
    n_prior = len(by.get("auto_prior", []))
    lines = [
        "# 本次运行摘要",
        "",
        f"- 时间：{datetime.now().isoformat(timespec='seconds')}",
        f"- dry_run：{apply_res.dry_run}",
        f"- 自动入库：{n_cal + n_prior}（calibrated {n_cal}｜prior {n_prior}）",
        f"- 异常队列：{len(by.get('exception', []))}",
        f"- 拒收：{len(by.get('reject', []))}",
        "",
        "## 写入明细（apply）",
    ]
    for rec in apply_res.applied:
        lines.append(
            f"- {rec['param_key']} = {rec['after']['value']}"
            f"（{rec['after']['status']}）← {'、'.join(rec['sources'])}")
    if apply_res.skipped:
        lines += ["", "## 跳过（apply 保护）"]
        for s in apply_res.skipped:
            lines.append(f"- {s['param_key']}：{s['reason']}")
    lines += ["", "## 异常队列（待人工裁决）"]
    for v in by.get("exception", []):
        lines.append(f"- [{v.candidate.target_key}] {v.note}")
    lines += ["", "## 拒收（记录原因）"]
    for v in by.get("reject", []):
        lines.append(f"- [{v.candidate.target_key}] {v.note}")
    with open(os.path.join(run_dir, "summary.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    ex_lines = ["# 异常队列（待人工裁决）", ""]
    exc = by.get("exception", [])
    if not exc:
        ex_lines.append("（本次没有异常——全自动处理完毕）")
    for v in exc:
        ex_lines.append(f"## {v.candidate.target_key}")
        ex_lines.append(f"- 结论：{v.note}")
        for s in v.sources:
            pg = f" 第{s.page}页" if s.page else ""
            ex_lines.append(f"- 来源：{s.file}{pg}（{s.source_level} 级 / {s.kind}）")
            if s.quote:
                ex_lines.append(f"  原文：{s.quote}")
        raw_txt = f"（原文串 {v.candidate.value_raw}）" if v.candidate.value_raw else ""
        ex_lines.append(f"- 候选值：{v.candidate.value}{raw_txt}")
        if v.candidate.derivation:
            ex_lines.append(
                f"- 推算：{v.candidate.derivation}"
                f"（原料：{'、'.join(v.candidate.derivation_inputs)}）")
        ex_lines.append(f"- 数据时点：{v.candidate.as_of}")
        ex_lines.append("")
    with open(os.path.join(run_dir, "exceptions.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(ex_lines) + "\n")


# ---------------------------------------------------------------------------
# 子命令
# ---------------------------------------------------------------------------

def cmd_run(args) -> int:
    inbox = os.path.join(_DATA_ROOT, "inbox")
    snapshots = os.path.join(_DATA_ROOT, "snapshots")
    runs = os.path.join(_DATA_ROOT, "runs")
    l1_root = os.path.join(_PROJECT, "L1")

    files = [
        f for f in sorted(os.listdir(inbox))
        if f.lower().endswith((".pdf", ".png", ".jpg", ".jpeg"))
    ] if os.path.isdir(inbox) else []
    if not files:
        print("inbox 里没有文件：把年报/公告/研报的 PDF 或截图放进去再跑。")
        return 1

    print("=== L1 数据充入器 · run ===")
    print(f"待处理 {len(files)} 份：{'、'.join(files)}")
    if args.mock:
        print("（mock 模式：不联网，只验证管道）")
    if args.dry_run:
        print("（dry-run：预演，不写回文件）")

    llm = _build_llm(args)
    cq = ChainQuery(l1_root)
    targets = build_targets(cq)
    allow = load_glossary_allowset(
        os.path.join(l1_root, "ontology", "glossary.yaml"))
    render_dir = os.path.join(snapshots, "render")
    os.makedirs(render_dir, exist_ok=True)

    reports = []
    for fn in files:
        src = os.path.join(inbox, fn)
        sha = sha256_of(src)
        snap = os.path.join(snapshots, fn)
        if not os.path.exists(snap):
            shutil.copy2(src, snap)

        if fn.lower().endswith(".pdf"):
            pages = ingest_pdf(src, out_dir=render_dir, render="auto")
        else:
            pages = [ingest_image(src, out_dir=render_dir)]

        as_of = args.as_of or _guess_as_of(fn)

        def _progress(i: int, total: int) -> None:
            print(f"\r    {fn} 抽取 {i}/{total} 页…", end="", flush=True)

        eres = extract_document(
            pages, llm,
            source_file=fn, sha256=sha, targets=targets,
            source_level=args.level, as_of=as_of,
            vision=args.vision, prescreen=not args.no_prescreen,
            max_pages=args.limit,
            progress=_progress,
        )
        print(f"\r  {fn}: {eres.pages_total} 页 → 预筛 {eres.pages_screened} 页"
              f" → 抽取 {eres.pages_extracted} 页 → 候选 {len(eres.candidates)}"
              f"（坏条目 {eres.bad_items}，失败页 {eres.llm_errors}）")

        text_of = {(fn, p.page): p.text for p in pages}
        for c in eres.candidates:
            reports.append(validate_candidate(
                c, page_text=text_of.get((fn, c.source.page), ""),
                cq=cq, allowset=allow))

    verdicts = adjudicate(reports)
    by = group_by_action(verdicts)
    res = apply_verdicts(
        verdicts, l1_root=l1_root, chain_id="pv", runs_dir=runs,
        dry_run=args.dry_run)

    run_dir = os.path.join(runs, res.run_id)
    _write_outputs(run_dir, verdicts, res)

    n_cal = len(by.get("auto_calibrated", []))
    n_prior = len(by.get("auto_prior", []))
    print()
    print("=== 完成 ===")
    print(f"候选 {len(reports)} 条 → 自动入库 {n_cal + n_prior}"
          f"（calibrated {n_cal}｜prior {n_prior}）｜ "
          f"异常 {len(by.get('exception', []))} ｜ "
          f"拒收 {len(by.get('reject', []))}")
    if res.applied:
        action = "将写入" if args.dry_run else "已写入"
        print(f"{action} {len(res.applied)} 条 → 项目/L1/params/pv.yaml")
    if res.skipped:
        print(f"跳过 {len(res.skipped)} 条（见摘要）")
    for e in res.errors:
        print(f"[!] {e}")
    print(f"产物目录：{run_dir}")
    print("提示：status 看覆盖率；review 看异常清单。")
    return 0


def cmd_status(args) -> int:
    l1_root = os.path.join(_PROJECT, "L1")
    cq = ChainQuery(l1_root)
    recs = cq.all_params("pv")
    n = len(recs)
    cal = [r for r in recs if r.status.value == "calibrated"]
    prior = [r for r in recs if r.status.value == "prior_uncalibrated"]
    print("=== 参数覆盖率（pv）===")
    print(f"已校准 {len(cal)}/{n}（{len(cal) / n:.0%}）｜"
          f" 先验 {len(prior)} ｜ 未校准 {n - len(cal) - len(prior)}")
    print()
    for r in recs:
        val = "null" if r.value is None else str(r.value)
        mark = {"calibrated": "[C]", "prior_uncalibrated": "[P]"}.get(
            r.status.value, "[ ]")
        print(f"  {mark} {r.param_key} = {val}")
    return 0


def cmd_review(args) -> int:
    """异常队列查看 + 交互式裁决（--interactive）。

    只读模式：打印最近一次运行的异常清单（含来源、原文、候选值）；
    交互模式：逐条裁决（确认/改值/否决/跳过），裁决结果直接写回
    （走 apply_manual_value 人工通道：备份 + 台账 + 审计一样不少）。
    """
    runs = os.path.join(_DATA_ROOT, "runs")
    latest, tag = None, ""
    if os.path.isdir(runs):
        for d in sorted(os.listdir(runs), reverse=True):
            cand = os.path.join(runs, d, "exceptions.md")
            if os.path.exists(cand):
                latest, tag = cand, d
                break
    if not latest:
        print("还没跑过 run（或没有异常清单）——先跑：l1 run")
        return 1
    print(f"=== 最近一次运行（{tag}）的异常清单 ===")
    print()
    with open(latest, encoding="utf-8") as f:
        content = f.read()
    print(content)

    if not getattr(args, "interactive", False):
        print("提示：加 --interactive 可逐条裁决（确认/改值/否决），")
        print("     裁决结果自动写回（备份+台账+审计）。")
        return 0

    if "（本次没有异常" in content:
        print("没有待裁决异常，无需交互。")
        return 0

    # ---- 交互式裁决 ----
    items = _parse_exceptions(content)
    if not items:
        print("异常清单解析失败（格式异常）——请对照上面内容人工处理。")
        return 1
    print(f"共 {len(items)} 条待裁决。每条可选：")
    print("  y = 确认候选值入库 | 数值 = 改值后入库 | n = 否决（不动） |"
          " s = 跳过 | q = 退出")
    print()
    l1_root = os.path.join(_PROJECT, "L1")
    cq = ChainQuery(l1_root)
    done = 0
    for i, item in enumerate(items, 1):
        key = item["param_key"]
        print(f"--- [{i}/{len(items)}] {key} ---")
        print(f"  结论：{item['reason']}")
        for s in item["sources"]:
            print(f"  {s}" if s.startswith(("来源：", "原文：")) else f"  来源：{s}")
        val_txt = item["value"] if item["value"] else "（空）"
        raw_txt = f"（原文串 {item['value_raw']}）" if item["value_raw"] else ""
        print(f"  候选值：{val_txt}{raw_txt}")
        if item.get("derivation"):
            print(f"  推算：{item['derivation']}")
        rec = cq.get_param(key)
        cur = "null" if rec.value is None else rec.value
        print(f"  当前值：{cur}（{rec.status.value}）")
        try:
            raw = input("  裁决 [y/数值/n/s/q]: ").strip()
        except EOFError:  # 非交互环境（管道/脚本）——按跳过处理，不崩
            print("（非交互环境：本条跳过）")
            continue
        if raw.lower() == "q":
            break
        if raw.lower() in ("", "s"):
            print("  已跳过。")
            continue
        if raw.lower() == "n":
            print("  已否决（不写入）。")
            continue
        try:
            if raw.lower() == "y":
                if not item["value"]:
                    print("  候选值为空（推算候选）——请直接输入数值。")
                    continue
                val = float(item["value"])
            else:
                val = float(raw)
        except ValueError:
            print("  输入无法识别为数值——跳过（可重跑 review --interactive）。")
            continue
        src = _best_source(item)
        try:
            rec2 = apply_manual_value(
                l1_root=l1_root, runs_dir=runs, param_key=key,
                value=val, as_of=item.get("as_of") or _today(),
                caliber=rec.caliber, source=src.get("source"),
                note=f"人工裁决（{item['reason'][:60]}）",
                decided_by="human-review")
        except Exception as e:  # noqa: BLE001
            print(f"  [X] 写回失败：{e}")
            continue
        print(f"  已写入：{key} = {rec2['after']['value']}"
              f"（{rec2['after']['status']}）")
        done += 1
    print()
    print(f"裁决完成：写入 {done} 条。审计见 runs/manual/manual_log.jsonl")
    return 0


def _parse_exceptions(content: str) -> list[dict]:
    """解析 exceptions.md → [{param_key, reason, sources, value, value_raw}]。"""
    items: list[dict] = []
    cur: dict | None = None
    for line in content.splitlines():
        s = line.strip()
        if s.startswith("## "):
            if cur:
                items.append(cur)
            cur = {"param_key": s[3:].strip(), "reason": "",
                   "sources": [], "value": "", "value_raw": "", "as_of": ""}
        elif cur is not None:
            # 注意：前缀含 "- "（2 字符）+ 中文标签 + "："——切片长度按
            # len() 精确算，2026-09-22 修（此前 s[4:] 多截出一个冒号）。
            if s.startswith("- 结论："):
                cur["reason"] = s[len("- 结论："):].strip()
            elif s.startswith("- 来源："):
                cur["sources"].append(s[len("- 来源："):].strip())
            elif s.startswith("原文："):
                cur["sources"].append("原文：" + s[len("原文："):].strip())
            elif s.startswith("- 数据时点："):
                cur["as_of"] = s[len("- 数据时点："):].strip()
            elif s.startswith("- 推算："):
                cur["derivation"] = s[len("- 推算："):].strip()
            elif s.startswith("- 候选值："):
                # 原文串可能为空（推算候选）——用 (.*) 而非 (.+)
                m = re.match(r"- 候选值：([^（(]*)(?:（原文串 (.*)）)?", s)
                if m:
                    cur["value"] = (m.group(1) or "").strip()
                    cur["value_raw"] = (m.group(2) or "").strip()
    if cur:
        items.append(cur)
    return [i for i in items if i["param_key"]]


def _best_source(item: dict) -> dict:
    """从异常条目提取来源锚点（文件/页/摘录/级别），供人工写回登记台账。

    解析格式："文件名.pdf 第N页（B 级 / text）" + "原文：..."。
    找不到文件或原文时返回空 dict（人工写回将降级为 prior——无证据不 calibrated）。
    """
    m = re.search(r"([^\\/]+\.pdf)\s*第(\d+)页（([ABC])\s*级", " ".join(item["sources"]))
    quote = ""
    for s in item["sources"]:
        if s.startswith("原文："):
            quote = s[3:].strip()
            break
    if not m or not quote:
        return {}
    return {
        "source": SourceRef(
            file=m.group(1), sha256="", page=int(m.group(2)),
            quote=quote, source_level=m.group(3), kind="text"),
        "as_of": "",
    }


def _today() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _cmd_redirect_hint(param_key: str) -> str:
    """CMD 重定向陷阱检测（2026-09-22 用户实测踩坑）。

    症状：`l1 fill edge:a->b.name 1.0` 在 CMD 里，`>` 被当作重定向符——
    程序只收到 `edge:a-`（截断），后面内容被写进一个文件名同名的垃圾文件，
    且屏幕无任何输出（stdout 已重定向）。
    本提示走 stderr 打印——重定向场景下 stderr 仍显示在屏幕，用户能看到。
    """
    if not (param_key.endswith("-") or param_key.endswith("–")):
        return ""
    lines = [
        "",
        "[!] 检测到 CMD 重定向陷阱：参数键末尾是 '-'——",
        "    CMD 把 '->' 里的 '>' 当成了输出重定向符：参数被截断、",
        "    屏幕输出被写进了垃圾文件（所以你看不到任何显示）。",
        "    修复：用双引号包住参数键（CMD / PowerShell 都适用）：",
        f'      l1 fill "{param_key.rstrip("->–")}->目标名.参数名" 数值',
    ]
    # 顺带指出疑似垃圾文件（近 5 分钟内新建、形如 参数名.参数名 的文件）
    try:
        import time as _time
        for f in os.listdir(os.getcwd()):
            fp = os.path.join(os.getcwd(), f)
            if not os.path.isfile(fp):
                continue
            if f.endswith((".py", ".md", ".bat", ".txt", ".yaml", ".csv")):
                continue
            if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*", f) \
                    and _time.time() - os.path.getmtime(fp) < 300:
                lines.append(f"    另：目录下多出的 '{f}' 就是被重定向的输出，可删除。")
    except OSError:
        pass
    lines.append("")
    return "\n".join(lines)


def _range_warning(param_key: str, value: float) -> str:
    """数值区间提醒（不拦，只提示——人工填报时人有权决定）。

    按参数名查 sanity 区间（与 validate 门同源）；越界给提示，常见原因
    是百分数写法 vs 小数制；确为特殊情形（如超额转嫁）可继续。
    """
    name = param_key.rsplit(".", 1)[-1]
    rng = DEFAULT_RANGES.get(name)
    if rng and not (rng[0] <= value <= rng[1]):
        return (f"[!] 数值 {value} 超出该参数的 sanity 区间 "
                f"[{rng[0]}, {rng[1]}]——常见原因：百分数写法 vs 小数制；"
                "确属特殊情形（如超额转嫁）可继续。")
    return ""


def cmd_fill(args) -> int:
    """人工填报：直接给参数写值（无异常也要补数据时的通道）。

    与 review 交互裁决共用人工通道（apply_manual_value）：
    给了 --evidence-file/--quote → 可标 calibrated 并登记 E 号；
    没给证据 → 强制 prior_uncalibrated（无证据不 calibrated）。
    错误信息走 stderr（CMD 重定向场景下仍可见）。
    """
    l1_root = os.path.join(_PROJECT, "L1")
    runs = os.path.join(_DATA_ROOT, "runs")
    cq = ChainQuery(l1_root)
    try:
        rec = cq.get_param(args.param_key)
    except Exception as e:  # noqa: BLE001
        hint = _cmd_redirect_hint(args.param_key)
        print(f"[X] 参数键非法：{e}{hint}", file=sys.stderr)
        return 1
    if rec is None:
        print(f"[X] params 中无此条目：{args.param_key}", file=sys.stderr)
        return 1
    try:
        value = float(args.value)
    except ValueError:
        print(f"[X] --value 非数值：{args.value!r}", file=sys.stderr)
        return 1

    source = None
    if args.evidence_file and args.quote:
        page = args.page if args.page else None
        sha = ""
        snap = os.path.join(_DATA_ROOT, "snapshots", args.evidence_file)
        if os.path.exists(snap):
            sha = sha256_of(snap)
        source = SourceRef(
            file=args.evidence_file, sha256=sha, page=page,
            quote=args.quote, source_level=args.level, kind="text")

    warn = _range_warning(args.param_key, value)
    print(f"参数：{args.param_key}")
    print(f"  现值：{'null' if rec.value is None else rec.value}"
          f"（{rec.status.value}） → 新值：{value}")
    print(f"  证据：{'有（' + args.evidence_file + '）' if source else '无（将标 prior_uncalibrated）'}")
    if warn:
        print(warn)
    if not args.yes:
        raw = input("确认写入？[y/N]: ").strip().lower()
        if raw != "y":
            print("已取消。")
            return 0
    note = args.note or "人工填报"
    if warn:
        note = f"{note}｜{warn[:90]}"
    try:
        out = apply_manual_value(
            l1_root=l1_root, runs_dir=runs, param_key=args.param_key,
            value=value, as_of=args.as_of or _today(),
            source=source, note=note,
            decided_by="human-fill")
    except Exception as e:  # noqa: BLE001
        print(f"[X] 写回失败：{e}", file=sys.stderr)
        return 1
    print(f"已写入：{out['param_key']} = {out['after']['value']}"
          f"（{out['after']['status']}）")
    print("审计见 runs/manual/manual_log.jsonl")
    return 0


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="l1_intake", description="L1 数据充入器 · 命令行入口")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_run = sub.add_parser(
        "run", help="处理 inbox 全部文件（解析→抽取→校验→分级→写回）")
    p_run.add_argument("--mock", action="store_true",
                       help="Mock LLM（不联网，只验证管道）")
    p_run.add_argument("--vision", action="store_true",
                       help="启用视觉通道（无文本层页直读渲染图）")
    p_run.add_argument("--dry-run", dest="dry_run", action="store_true",
                       help="预演：不写回 YAML")
    p_run.add_argument("--level", default="B", choices=["A", "B", "C"],
                       help="来源级别（默认 B＝定期报告）")
    p_run.add_argument("--as-of", dest="as_of", default=None,
                       help="数据时点（默认按文件名年份推 YYYY-12-31）")
    p_run.add_argument("--limit", type=int, default=None,
                       help="每份文档最多抽取的页数（控制 token 成本）")
    p_run.add_argument("--no-prescreen", dest="no_prescreen",
                       action="store_true",
                       help="关闭关键词预筛（全部页送抽取，贵）")
    # ---- LLM 配置（命令行 > 环境变量 > 内置默认）----
    p_run.add_argument("--model", default=None,
                       help="模型名（默认读环境变量 LLM_MODEL，"
                            "否则 deepseek-v4-flash）")
    p_run.add_argument("--base-url", dest="base_url", default=None,
                       help="接口地址（默认读环境变量 LLM_BASE_URL，"
                            "否则 https://api.deepseek.com）")
    p_run.add_argument("--api-key", dest="api_key", default=None,
                       help="临时密钥（本次有效；长期请用 setx 设环境变量）")
    p_run.add_argument("--max-tokens", dest="max_tokens", type=int, default=None,
                       help="单次输出预算（默认 16384；推理模型思考也吃预算，"
                            "调小可能致正文为空）")
    p_run.set_defaults(fn=cmd_run)

    p_status = sub.add_parser("status", help="参数覆盖率")
    p_status.set_defaults(fn=cmd_status)

    p_review = sub.add_parser(
        "review", help="查看异常队列（--interactive 逐条裁决写回）")
    p_review.add_argument("--interactive", "-i", action="store_true",
                          help="逐条交互裁决（y/数值/n/s/q），结果自动写回")
    p_review.set_defaults(fn=cmd_review)

    p_fill = sub.add_parser(
        "fill", help="人工填报：直接给参数写值（带留痕）",
        epilog='注意：CMD 里 "->" 的 > 是重定向符——参数键必须加引号，'
               '如： l1 fill "edge:a->b.cost_share" 0.5')
    p_fill.add_argument(
        "param_key",
        help='参数键（如 "edge:seg_a->seg_b.cost_share"——'
             'CMD 下必须加双引号，否则 > 被当重定向符）')
    p_fill.add_argument("value", help="数值（小数制，如 0.85）")
    p_fill.add_argument("--as-of", dest="as_of", default=None,
                        help="数据时点（默认今天）")
    p_fill.add_argument("--evidence-file", dest="evidence_file", default=None,
                        help="证据文件名（须在 snapshots/ 里有快照）")
    p_fill.add_argument("--quote", default=None,
                        help="原文摘录（与 --evidence-file 配对）")
    p_fill.add_argument("--page", type=int, default=None, help="页码")
    p_fill.add_argument("--level", default="B", choices=["A", "B", "C"],
                        help="证据级别（默认 B）")
    p_fill.add_argument("--note", default=None, help="备注")
    p_fill.add_argument("--yes", "-y", action="store_true",
                        help="跳过确认（脚本化用）")
    p_fill.set_defaults(fn=cmd_fill)

    args = parser.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())

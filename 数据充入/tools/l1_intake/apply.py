# -*- coding: utf-8 -*-
"""tools/l1_intake/apply.py — 写回层：YAML 定点写回 + 证据台账 + 审计日志

★ 写回白名单（硬约束，代码级执法——不靠自觉）：
    本工具只允许修改**两个文件**（相对 L1 根目录）：
        L1/params/<chain>.yaml      参数五件套（value/status/evidence_ids/as_of）
        L1/config/thresholds.yaml   阈值条目（value/basis/evidence_ids）
    L1/chains/ 与 L1/ontology/glossary.yaml 一律拒绝写入——
    拓扑与口径是"公共语言"，冻结；变更必须走人工评审。
    执法点：check_writable()，任何写路径先过它。

写回方式：定点行级修改（保注释、保结构）
    1. 文本按缩进层级逐级定位到 value/status/evidence_ids/as_of 行；
    2. 只替换这几行，文件其余部分一字不动（注释是纪律的一部分，一个不丢）；
    3. 写回前备份（runs/backups/<run_id>/）；写回后重载校验
       （L2 ChainQuery），失败自动恢复备份。

两条覆盖保护（保守优先）：
    - 口径不一致（现有前缀 ≠ 候选前缀）→ 跳过转人工，不自动改 caliber；
    - 已 calibrated 的条目、新值不同 → 跳过转人工（防重跑覆盖）。

配套账本：
    evidence_ledger.csv  证据台账——每条来源分配 E 号（E001 起，同证据去重）；
                         YAML 的 evidence_ids 引用 E 号（E 号格式与 L2 校验
                         对齐），未来迁入 L1/corpus/index.csv（模块1 接管）。
    applied_log.jsonl    审计日志——每条写入的 改前/改后/证据/来源/时间。
"""
from __future__ import annotations

import csv
import json
import os
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Iterable

import yaml

from .schemas import SourceRef, Verdict, VerdictAction
from .validate import caliber_prefix

__all__ = [
    "ApplyError",
    "ApplyResult",
    "EvidenceLedger",
    "check_writable",
    "apply_verdicts",
    "apply_manual_value",
    "apply_threshold_value",
]

#: 写回白名单（新增可写目标必须在此登记——纪律）
_WRITABLE_PARAMS_DIR = "params"                 # params/<chain>.yaml 全部允许
_WRITABLE_CONFIG_FILES = {"thresholds.yaml"}    # config/ 下仅此一个


class ApplyError(Exception):
    """写回层错误（白名单拒绝 / 定位失败 / 校验失败）。"""


# ---------------------------------------------------------------------------
# 白名单执法
# ---------------------------------------------------------------------------

def check_writable(path: str, l1_root: str) -> str:
    """白名单执法：返回目标类别（"params" / "config"）；越界抛 ApplyError。"""
    rel = os.path.relpath(os.path.abspath(path), os.path.abspath(l1_root))
    if rel.startswith("..") or os.path.isabs(rel):
        raise ApplyError(f"白名单执法：路径越出 L1 根目录——{path}")
    parts = rel.replace("\\", "/").split("/")
    if (
        len(parts) == 2
        and parts[0] == _WRITABLE_PARAMS_DIR
        and parts[1].endswith((".yaml", ".yml"))
    ):
        return "params"
    if (
        len(parts) == 2
        and parts[0] == "config"
        and parts[1] in _WRITABLE_CONFIG_FILES
    ):
        return "config"
    raise ApplyError(
        "白名单执法：只允许修改 params/*.yaml 与 config/thresholds.yaml；"
        f"拒绝写入 {rel}（chains 与 glossary 冻结——变更走人工评审）"
    )


# ---------------------------------------------------------------------------
# 文本级定位与格式化
# ---------------------------------------------------------------------------

def _locate(lines: list[str], path: list[str]) -> int:
    """按缩进层级定位 path 末级键的行号（0 起）。

    path[0] 为无缩进顶层键；每深入一级缩进 +2 空格。
    匹配 "{indent}{seg}:" 且其后为 行尾/空格/#（避免前缀误配）。
    """
    start, pos = 0, -1
    for depth, seg in enumerate(path):
        indent = " " * (2 * depth)
        needle = f"{indent}{seg}:"
        found = -1
        for i in range(start, len(lines)):
            ln = lines[i].rstrip("\r\n")
            if ln.startswith(needle):
                rest = ln[len(needle):]
                if rest == "" or rest[0] in " \t#":
                    found = i
                    break
        if found < 0:
            raise ApplyError(
                f"YAML 定位失败：{'.'.join(path)}（层级 {depth} 缺 {seg!r}）"
            )
        pos, start = found, found + 1
    return pos


def _raw_value(line: str) -> str:
    """取 "      value: null" 的值部分（"null"）。"""
    return line.split(":", 1)[1].strip() if ":" in line else ""


def _fmt_num(v: float) -> str:
    s = f"{float(v):.6f}".rstrip("0").rstrip(".")
    return s or "0"


def _fmt_scalar(v) -> str:
    """标量/列表 → YAML 文本片段（数值去浮点尾巴；含特殊字符加引号）。"""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return _fmt_num(v)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_fmt_scalar(x) for x in v) + "]"
    s = str(v)
    if ":" in s or "#" in s or s != s.strip():
        s = '"' + s.replace('"', '\\"') + '"'
    return s


def _newline_of(lines: list[str]) -> str:
    for ln in lines:
        if ln.endswith("\r\n"):
            return "\r\n"
        if ln.endswith("\n"):
            return "\n"
    return "\n"


# ---------------------------------------------------------------------------
# 证据台账
# ---------------------------------------------------------------------------

_LEDGER_HEADER = ["e_id", "file", "sha256", "page", "quote",
                  "source_level", "kind", "registered_at", "used_for"]


class EvidenceLedger:
    """证据台账：来源锚点 → E 号（E001 起）。同证据（文件+页+摘录）去重复用。"""

    def __init__(self, csv_path: str):
        self.csv_path = csv_path
        self._rows: list[dict] = []
        self._index: dict[tuple, str] = {}
        if os.path.isfile(csv_path):
            with open(csv_path, encoding="utf-8", newline="") as f:
                for row in csv.DictReader(f):
                    self._rows.append(dict(row))
                    self._index[self._key_of_row(row)] = row["e_id"]
        self._seq = max(
            (int(r["e_id"][1:]) for r in self._rows
             if str(r.get("e_id", "")).startswith("E")),
            default=0,
        )

    @staticmethod
    def _key_of_row(row: dict) -> tuple:
        return (row.get("file", ""), str(row.get("page", "")),
                row.get("quote", ""))

    @classmethod
    def _key_of_src(cls, src: SourceRef) -> tuple:
        return (src.file, "" if src.page is None else str(src.page), src.quote)

    def register(self, src: SourceRef, used_for: str = "", now: str = "") -> str:
        k = self._key_of_src(src)
        if k in self._index:
            return self._index[k]
        self._seq += 1
        e_id = f"E{self._seq:03d}"
        self._rows.append({
            "e_id": e_id,
            "file": src.file,
            "sha256": src.sha256,
            "page": "" if src.page is None else str(src.page),
            "quote": src.quote,
            "source_level": src.source_level,
            "kind": src.kind,
            "registered_at": now,
            "used_for": used_for,
        })
        self._index[k] = e_id
        return e_id

    def flush(self) -> None:
        d = os.path.dirname(os.path.abspath(self.csv_path))
        os.makedirs(d, exist_ok=True)
        with open(self.csv_path, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=_LEDGER_HEADER)
            w.writeheader()
            w.writerows(self._rows)


# ---------------------------------------------------------------------------
# 主入口：params 写回
# ---------------------------------------------------------------------------

@dataclass
class ApplyResult:
    run_id: str
    dry_run: bool = False
    applied: list[dict] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    backup_dir: str = ""

    @property
    def ok(self) -> bool:
        return not self.errors


def _param_path(target_key: str) -> list[str]:
    """params 拼键 → YAML 文本路径。

    "edge:seg_a->seg_b.cost_share"  → ["edges", "seg_a->seg_b", "cost_share"]
    "segment:seg_x.cr5"             → ["segments", "seg_x", "cr5"]
    "loop:demand_backlash.time_lag" → ["loops", "demand_backlash", "time_lag"]
    """
    head, _, name = target_key.partition(".")
    if not head or not name:
        raise ApplyError(f"非法参数键: {target_key!r}")
    prefix, _, host = head.partition(":")
    section = {"edge": "edges", "segment": "segments", "loop": "loops"}.get(prefix)
    if section is None or not host:
        raise ApplyError(f"非法参数键前缀: {target_key!r}")
    return [section, host, name]


def _reload_check(l1_root: str) -> None:
    """写回后的重载校验（L2 全量加载校验——失败即回滚依据）。"""
    from L2.chain_query import ChainQuery
    ChainQuery(l1_root)


def apply_verdicts(
    verdicts: Iterable[Verdict],
    *,
    l1_root: str,
    chain_id: str = "pv",
    runs_dir: str,
    ledger_path: str | None = None,
    now_fn: Callable[[], datetime] = datetime.now,
    dry_run: bool = False,
) -> ApplyResult:
    """把裁决清单写回 params YAML（只处理 AUTO_CALIBRATED / AUTO_PRIOR）。

    安全链：白名单 → 逐条定点替换（口径/覆盖保护）→ 备份 → 写盘 →
    重载校验（失败自动回滚）→ 台账 + 审计日志。
    dry_run=True：只演算不写盘（返回将写入的内容，供 review 预演）。
    """
    params_path = os.path.join(l1_root, "params", f"{chain_id}.yaml")
    check_writable(params_path, l1_root)

    todo = [
        v for v in verdicts
        if v.action in (VerdictAction.AUTO_CALIBRATED, VerdictAction.AUTO_PRIOR)
    ]
    now = now_fn()
    result = ApplyResult(run_id=now.strftime("%Y%m%d-%H%M%S"), dry_run=dry_run)
    if not todo:
        return result

    ledger = EvidenceLedger(
        ledger_path or os.path.join(runs_dir, "evidence_ledger.csv"))
    with open(params_path, encoding="utf-8") as f:
        lines = f.read().splitlines(keepends=True)
    nl = _newline_of(lines)
    now_iso = now.isoformat(timespec="seconds")

    audit: list[dict] = []
    for v in todo:
        try:
            audit.append(_apply_one(lines, v, ledger, nl, now_iso))
        except ApplyError as e:
            result.skipped.append(
                {"param_key": v.candidate.target_key, "reason": str(e)})

    if not audit:
        return result
    result.applied = audit
    if dry_run:
        return result

    os.makedirs(runs_dir, exist_ok=True)
    backup_dir = os.path.join(runs_dir, "backups", result.run_id)
    os.makedirs(backup_dir, exist_ok=True)
    backup_file = os.path.join(backup_dir, os.path.basename(params_path))
    shutil.copy2(params_path, backup_file)
    result.backup_dir = backup_dir

    with open(params_path, "w", encoding="utf-8", newline="") as f:
        f.write("".join(lines))

    try:
        _reload_check(l1_root)
    except Exception as e:  # noqa: BLE001 —— 写坏即回滚（失败安全）
        shutil.copy2(backup_file, params_path)
        result.errors.append(f"写回后校验失败，已自动回滚：{e}")
        result.applied = []
        return result

    ledger.flush()
    run_dir = os.path.join(runs_dir, result.run_id)
    os.makedirs(run_dir, exist_ok=True)
    with open(os.path.join(run_dir, "applied_log.jsonl"), "w",
              encoding="utf-8") as f:
        for rec in audit:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return result


def _apply_one(
    lines: list[str],
    v: Verdict,
    ledger: EvidenceLedger,
    nl: str,
    now_iso: str,
) -> dict:
    """单条裁决的定点写回（就地修改 lines）。返回审计记录。"""
    key = v.candidate.target_key
    path = _param_path(key)

    v_i = _locate(lines, path + ["value"])
    s_i = _locate(lines, path + ["status"])
    e_i = _locate(lines, path + ["evidence_ids"])
    a_i = _locate(lines, path + ["as_of"])
    c_i = _locate(lines, path + ["caliber"])

    # 覆盖保护 1：口径一致性（不一致转人工，不自动改 caliber）
    cur_pref = caliber_prefix(_raw_value(lines[c_i]))
    cand_pref = caliber_prefix(v.candidate.caliber)
    if cur_pref != cand_pref:
        raise ApplyError(
            f"口径不一致：现有 {cur_pref!r} vs 候选 {cand_pref!r}"
            "—— caliber 不自动改，转人工复核"
        )

    # 覆盖保护 2：现有 calibrated 且值不同 → 转人工（防重跑覆盖）
    cur_status = _raw_value(lines[s_i])
    cur_value = _raw_value(lines[v_i])
    new_value = (
        v.agreed_value if v.agreed_value is not None else v.candidate.value
    )
    if cur_status == "calibrated" and cur_value not in ("null", ""):
        try:
            same = abs(float(cur_value) - float(new_value)) <= 1e-9
        except ValueError:
            same = False
        if not same:
            raise ApplyError(
                f"现有 calibrated 值 {cur_value} 与新值 {new_value} 不同"
                "——覆盖需人工确认"
            )

    sources = v.sources or (v.candidate.source,)
    e_ids = [ledger.register(s, used_for=key, now=now_iso) for s in sources]

    before = {
        "value": cur_value,
        "status": cur_status,
        "evidence_ids": _raw_value(lines[e_i]),
        "as_of": _raw_value(lines[a_i]),
    }
    indent = " " * (2 * len(path))
    lines[v_i] = f"{indent}value: {_fmt_num(new_value)}{nl}"
    lines[s_i] = f"{indent}status: {v.planned_status}{nl}"
    lines[e_i] = f"{indent}evidence_ids: [{', '.join(e_ids)}]{nl}"
    lines[a_i] = f'{indent}as_of: "{v.candidate.as_of}"{nl}'

    return {
        "ts": now_iso,
        "param_key": key,
        "action": v.action.value,
        "before": before,
        "after": {
            "value": _fmt_num(new_value),
            "status": v.planned_status,
            "evidence_ids": e_ids,
            "as_of": str(v.candidate.as_of),
        },
        "e_ids": e_ids,
        "sources": [
            f"{s.file} p{s.page}（{s.source_level}/{s.kind}）" for s in sources
        ],
        "note": v.note,
        "derivation": (
            {
                "expr": v.candidate.derivation,
                "inputs": list(v.candidate.derivation_inputs),
            }
            if v.candidate.derivation else None
        ),
    }


# ---------------------------------------------------------------------------
# 人工通道（异常裁决 / 人工填报）——与自动写回共用安全链
# ---------------------------------------------------------------------------

def apply_manual_value(
    *,
    l1_root: str,
    runs_dir: str,
    param_key: str,
    value: float,
    as_of: str,
    chain_id: str = "pv",
    caliber: str = "",
    status: str = "",
    source: SourceRef | None = None,
    note: str = "",
    decided_by: str = "human",
    now_fn: Callable[[], datetime] = datetime.now,
) -> dict:
    """人工确认/人工填报的定点写回（apply_verdicts 的人工通道版本）。

    与自动写回的区别（人工已复核，放宽判断，收紧留痕）：
    - 不做口径一致性检查（人已对着原文核对）；白名单 / 备份 / 重载校验 /
      审计日志一样不少；
    - 覆盖已 calibrated 值时允许覆盖（人的明确决定），但审计记
      overrode_calibrated=true 留痕；
    - 证据纪律不放松：给了 source（file+quote）→ 可标 calibrated 并登记
      E 号；没给证据（纯人工判断）→ **强制 prior_uncalibrated**
      （无证据不能 calibrated——要么有证据要么是 null/prior）。
    返回审计记录 dict（已写入 runs/manual/manual_log.jsonl）。
    """
    params_path = os.path.join(l1_root, "params", f"{chain_id}.yaml")
    check_writable(params_path, l1_root)

    has_evidence = bool(source and source.file and source.quote)
    if not status:
        status = "calibrated" if has_evidence else "prior_uncalibrated"
    if status == "calibrated" and not has_evidence:
        raise ApplyError(
            "无证据不能标 calibrated——纯人工判断只能标 prior_uncalibrated"
            "（纪律：要么有证据要么是 null/prior）")
    if not as_of:
        raise ApplyError("人工写回必须给 as_of（数据时点）")
    if not (isinstance(value, (int, float)) and not isinstance(value, bool)):
        raise ApplyError(f"value 非数值: {value!r}")

    now = now_fn()
    now_iso = now.isoformat(timespec="seconds")
    ledger = EvidenceLedger(
        os.path.join(runs_dir, "evidence_ledger.csv"))
    with open(params_path, encoding="utf-8") as f:
        lines = f.read().splitlines(keepends=True)
    nl = _newline_of(lines)

    path = _param_path(param_key)
    v_i = _locate(lines, path + ["value"])
    s_i = _locate(lines, path + ["status"])
    e_i = _locate(lines, path + ["evidence_ids"])
    a_i = _locate(lines, path + ["as_of"])

    before = {
        "value": _raw_value(lines[v_i]),
        "status": _raw_value(lines[s_i]),
        "evidence_ids": _raw_value(lines[e_i]),
        "as_of": _raw_value(lines[a_i]),
    }
    overrode = (
        before["status"] == "calibrated"
        and before["value"] not in ("null", "")
    )

    indent = " " * (2 * len(path))
    e_ids: list[str] = []
    if has_evidence:
        e_ids = [ledger.register(source, used_for=param_key, now=now_iso)]
    lines[v_i] = f"{indent}value: {_fmt_num(value)}{nl}"
    lines[s_i] = f"{indent}status: {status}{nl}"
    if e_ids:
        lines[e_i] = f"{indent}evidence_ids: [{', '.join(e_ids)}]{nl}"
    lines[a_i] = f'{indent}as_of: "{as_of}"{nl}'

    backup_dir = os.path.join(runs_dir, "backups", now.strftime("%Y%m%d-%H%M%S"))
    os.makedirs(backup_dir, exist_ok=True)
    backup_file = os.path.join(backup_dir, os.path.basename(params_path))
    shutil.copy2(params_path, backup_file)

    with open(params_path, "w", encoding="utf-8", newline="") as f:
        f.write("".join(lines))

    try:
        _reload_check(l1_root)
    except Exception as e:  # noqa: BLE001 —— 写坏即回滚
        shutil.copy2(backup_file, params_path)
        raise ApplyError(f"写回后校验失败，已自动回滚：{e}") from e

    ledger.flush()
    rec = {
        "ts": now_iso,
        "param_key": param_key,
        "action": "manual",
        "decided_by": decided_by,
        "before": before,
        "after": {
            "value": _fmt_num(value),
            "status": status,
            "evidence_ids": e_ids or before["evidence_ids"],
            "as_of": as_of,
        },
        "overrode_calibrated": overrode,
        "source": (
            f"{source.file} p{source.page}（{source.source_level}）"
            if source and source.file else ""
        ),
        "note": note,
    }
    man_dir = os.path.join(runs_dir, "manual")
    os.makedirs(man_dir, exist_ok=True)
    with open(os.path.join(man_dir, "manual_log.jsonl"), "a",
              encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


# ---------------------------------------------------------------------------
# thresholds 写回（结构不同的第二个可写目标）
# ---------------------------------------------------------------------------

def apply_threshold_value(
    *,
    thresholds_path: str,
    l1_root: str,
    key_path: list[str],
    fields: dict,
    runs_dir: str,
    now_fn: Callable[[], datetime] = datetime.now,
    dry_run: bool = False,
) -> dict:
    """thresholds.yaml 单条目字段级写回（value / basis / evidence_ids …）。

    key_path：到条目层的路径（含 section），如 ["bargaining_power", "cr_high"]
              或 ["shock_transform", "certainty_map", "enforced"]；
    fields：  {字段名: 新值}——数值/字符串/列表自动格式化。

    纪律：只改已有字段行（不增删结构）；写前备份；写后 yaml 重载逐字段
    核对，失败回滚。返回 {"run_id", "before", "applied", "backup", "dry_run"}。
    """
    check_writable(thresholds_path, l1_root)
    now = now_fn()
    run_id = now.strftime("%Y%m%d-%H%M%S")

    with open(thresholds_path, encoding="utf-8") as f:
        lines = f.read().splitlines(keepends=True)
    nl = _newline_of(lines)
    indent = " " * (2 * len(key_path))

    before, after = {}, {}
    for name, val in fields.items():
        i = _locate(lines, list(key_path) + [name])
        before[name] = _raw_value(lines[i])
        after[name] = _fmt_scalar(val)
        lines[i] = f"{indent}{name}: {_fmt_scalar(val)}{nl}"

    out = {"run_id": run_id, "before": before, "applied": after,
           "backup": "", "dry_run": dry_run}
    if dry_run:
        return out

    os.makedirs(runs_dir, exist_ok=True)
    backup_dir = os.path.join(runs_dir, "backups", run_id)
    os.makedirs(backup_dir, exist_ok=True)
    backup_file = os.path.join(backup_dir, os.path.basename(thresholds_path))
    shutil.copy2(thresholds_path, backup_file)
    out["backup"] = backup_dir

    with open(thresholds_path, "w", encoding="utf-8", newline="") as f:
        f.write("".join(lines))

    try:
        with open(thresholds_path, encoding="utf-8") as f:
            data = yaml.safe_load(f)
        node = data
        for seg in key_path:
            node = node[seg]
        for name, val in fields.items():
            got = node[name]
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                if abs(float(got) - float(val)) > 1e-9:
                    raise ApplyError(
                        f"写后核对失败：{name} = {got!r}（期望 {val!r}）")
            elif got != val and str(got) != str(val):
                raise ApplyError(
                    f"写后核对失败：{name} = {got!r}（期望 {val!r}）")
    except ApplyError as e:
        shutil.copy2(backup_file, thresholds_path)
        raise ApplyError(f"阈值写回校验失败，已回滚：{e}") from e

    return out

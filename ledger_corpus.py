"""ledger_corpus.py — 证据台账语料检索（模块1 corpus_search 就位前的真实语料替身）

背景（2026-09-28 报告纠查）：
    数据充入工具链（数据充入/l1 run）把每条校准入档的证据登记进
    数据充入/runs/evidence_ledger.csv（E 号 / 来源文件 / 页码 / 原文摘录 /
    级别 / 用途），快照 PDF 存 数据充入/snapshots/。但主分析管道
    （run_cli → S3 证据采集）此前没有读它——报告只能吃「演示占位」。
    本模块把台账接进 deps["corpus"] 接口：

    - lookup(query) -> hit | None
        S3 正向需求（含参数键的 ER 文本，精确命中优先）与反方质询
        探针（中文短语，二字片段覆盖率打分，阈值 min_text_score）共用入口；
    - resolve(e_id) -> hit | None
        按证据号取回 Evidence 字段（参数溯源 / 事件来源解析用）。

    元数据反查链（口径 / 时点）：L1/params 的 ParamRecord（按 used_for 键，
    27/27 命中）→ 回退：来源文件名日期 → 登记时间；都拿不到就 not_applicable，
    绝不编造。

诚实纪律（与全项目同源）：
- 台账里没有 = 返回 None（上层走 DataGap / 占位声明），绝不静默编造；
- 命中即带 quote（原文摘录）与 locator（文件#页码）——引用可核验；
- 这不是"假语料"：条目全部来自已归档快照 PDF，可逐条回链。

模块1 的 corpus_search 正式实现就位后，本文件可作为其行为基准
（tests/test_ledger_corpus.py 保留为回归）；届时 run_cli 换注入即可。
"""

from __future__ import annotations

import calendar
import csv
import os
import re
from dataclasses import dataclass
from datetime import date, datetime

__all__ = ["LedgerEntry", "LedgerCorpus", "default_ledger_path"]

#: 台账在仓库中的默认相对路径（相对仓库根）
_LEDGER_REL = os.path.join("数据充入", "runs", "evidence_ledger.csv")
_SNAPSHOTS_REL = os.path.join("数据充入", "snapshots")

#: 参数键提取（ER 文本 "edge:seg_a->seg_b.cost_share 的取值（…）" 内嵌键）
_KEY_RE = re.compile(r"(?:edge|segment|loop):[A-Za-z0-9_>\-.]+")


def default_ledger_path(root: str) -> str:
    """仓库根 → 台账 CSV 路径（不判断存在性，由调用方决定）。"""
    return os.path.join(root, _LEDGER_REL)


def _clean_file(name: str) -> str:
    """来源文件名清理：去首尾空白与历史数据里误缀的前导全角冒号。"""
    return str(name).strip().lstrip("：:；; ").strip()


def _bigrams(s: str) -> set[str]:
    s = re.sub(r"\s+", "", str(s))
    return {s[i:i + 2] for i in range(len(s) - 1)}


def _coverage(word: str, text: str) -> float:
    """word 的二字片段在 text 中的覆盖率（0-1）。"""
    t, x = _bigrams(word), _bigrams(text)
    return len(t & x) / len(t) if t else 0.0


def _date_from_filename(fn: str) -> date | None:
    """从文件名解析数据时点（回退用）：2025年年度报告 → 12-31；
    _20260914 → 2026-09-14；_202603 → 2026-03-31；2025年4月 → 04-30。"""
    m = re.search(r"(20\d{2})\s*年\s*年度报告", fn)
    if m:
        return date(int(m.group(1)), 12, 31)
    m = re.search(r"(?<!\d)(20\d{2})(\d{2})(\d{2})(?!\d)", fn)
    if m and 1 <= int(m.group(2)) <= 12 and 1 <= int(m.group(3)) <= 31:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.search(r"(?<!\d)(20\d{2})(0[1-9]|1[0-2])(?!\d)", fn)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        return date(y, mo, calendar.monthrange(y, mo)[1])
    m = re.search(r"(20\d{2})\s*年\s*(\d{1,2})\s*月", fn)
    if m and 1 <= int(m.group(2)) <= 12:
        y, mo = int(m.group(1)), int(m.group(2))
        return date(y, mo, calendar.monthrange(y, mo)[1])
    return None


@dataclass(frozen=True)
class LedgerEntry:
    """台账单条：来源锚点 + 用途（param_key）+ 原文摘录。"""

    e_id: str
    file: str          # 已清理（无前导冒号）
    raw_file: str      # 台账原始值（查快照用）
    page: int | None
    quote: str
    source_level: str  # A / B / C
    kind: str          # text / ocr / vision
    registered_at: str
    used_for: str      # 参数键（edge:/segment:/loop:）——结构化检索锚点


class LedgerCorpus:
    """证据台账语料：deps["corpus"] 的真实数据实现。

    用法（run_cli 自动装配；测试可显式构造）：
        corpus = LedgerCorpus(ledger_csv, l1_root=..., snapshots_dir=...)
        corpus.lookup("edge:seg_polysilicon->seg_wafer.cost_share 的取值（…）")
        corpus.lookup("装机 需求")          # 反方质询探针（文本检索）
        corpus.resolve("E016")
    """

    def __init__(
        self,
        ledger_csv: str,
        l1_root: str | None = None,
        snapshots_dir: str | None = None,
        min_text_score: float = 0.6,
    ):
        if not os.path.isfile(ledger_csv):
            raise FileNotFoundError(f"证据台账不存在: {ledger_csv}")
        self.ledger_csv = os.fspath(ledger_csv)
        self.l1_root = l1_root
        self.snapshots_dir = snapshots_dir
        self.min_text_score = float(min_text_score)

        self._entries: list[LedgerEntry] = []
        self._by_id: dict[str, LedgerEntry] = {}
        self._by_used: dict[str, list[LedgerEntry]] = {}
        self._param_cache: dict[str, tuple] = {}
        self._cq = None
        self._load()

    # ------------------------------------------------------------------
    # 加载与索引
    # ------------------------------------------------------------------
    def _load(self) -> None:
        with open(self.ledger_csv, encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                e_id = str(r.get("e_id") or "").strip()
                if not e_id:
                    continue
                raw_file = str(r.get("file") or "")
                page_raw = str(r.get("page") or "").strip()
                entry = LedgerEntry(
                    e_id=e_id,
                    file=_clean_file(raw_file),
                    raw_file=raw_file,
                    page=int(page_raw) if page_raw.isdigit() else None,
                    quote=str(r.get("quote") or ""),
                    source_level=str(r.get("source_level") or "B").strip() or "B",
                    kind=str(r.get("kind") or "text"),
                    registered_at=str(r.get("registered_at") or ""),
                    used_for=str(r.get("used_for") or "").strip(),
                )
                self._entries.append(entry)
                self._by_id[e_id] = entry
                if entry.used_for:
                    self._by_used.setdefault(entry.used_for, []).append(entry)

    # ------------------------------------------------------------------
    # 元数据反查（口径 / 时点）
    # ------------------------------------------------------------------
    def _param_meta(self, used_for: str) -> tuple[str, date | None]:
        """参数键 → (caliber, as_of)。查 L1/params（ParamRecord），不中回退空。"""
        if not used_for or not self.l1_root:
            return ("not_applicable", None)
        if used_for in self._param_cache:
            return self._param_cache[used_for]
        caliber, as_of = "not_applicable", None
        try:
            from L2.chain_query import ChainQuery
            cq = getattr(self, "_cq", None)
            if cq is None:
                cq = ChainQuery(self.l1_root)
                self._cq = cq
            rec = cq.get_param(used_for)
            if rec is not None:
                caliber = rec.caliber or "not_applicable"
                if rec.as_of:
                    as_of = date.fromisoformat(str(rec.as_of)) \
                        if not isinstance(rec.as_of, date) else rec.as_of
        except Exception:  # noqa: BLE001 —— 元数据缺失不阻断检索（回退链兜底）
            pass
        self._param_cache[used_for] = (caliber, as_of)
        return (caliber, as_of)

    def _retrieved_at(self, entry: LedgerEntry) -> datetime | None:
        try:
            return datetime.fromisoformat(entry.registered_at)
        except (ValueError, TypeError):
            return None

    def _snapshot_path(self, entry: LedgerEntry) -> str | None:
        if not self.snapshots_dir:
            return None
        for fn in (entry.raw_file, entry.file):
            p = os.path.join(self.snapshots_dir, fn)
            if os.path.isfile(p):
                # 仓库根可能为 self.snapshots_dir 的上两级——统一给相对路径
                return p
        return None

    def _to_hit(self, entry: LedgerEntry) -> dict:
        """台账条目 → S3 消费的 hit dict（含 e_id，走台账号不另编）。

        字段来源链（拿不到就诚实置空，绝不编造）：
          caliber ← L1/params 的 ParamRecord（按 used_for 键）→ not_applicable；
          as_of   ← 证据级（文件名日期，描述来源本身）→ 参数声明的 as_of → None。
        """
        caliber, param_as_of = self._param_meta(entry.used_for)
        locator = f"{entry.file}#{entry.page}" if entry.page else entry.file
        return {
            "e_id": entry.e_id,
            "source_type": entry.source_level,
            "source_title": entry.file,
            "locator": locator,
            "as_of": _date_from_filename(entry.file) or param_as_of,
            "caliber": caliber,
            "quote": entry.quote or None,
            "url_or_path": self._snapshot_path(entry),
            "retrieved_at": self._retrieved_at(entry),
        }

    # ------------------------------------------------------------------
    # 检索接口（deps["corpus"] 契约）
    # ------------------------------------------------------------------
    def lookup(self, query: str) -> dict | None:
        """统一检索入口。三种模式（命中即返回，均无命中 → None）：

        1. 查询内嵌完整参数键（如 ER 文本）→ 精确匹配 used_for，多条取最新
           登记；键存在但无命中 → None（结构化锚定失败不回退文本，避免误引）；
        2. 查询形如 "key:<子串>"（反方探针的结构化锚点）→ used_for 子串
           匹配，多条取最新登记；
        3. 中文短语（文本回退）→ 二字片段覆盖率打分，阈值 min_text_score，
           最高分命中；无条目过线 → None（宁可返回缺口，不硬凑证据）。
        """
        q = str(query or "").strip()
        if not q:
            return None
        if q.startswith("key:"):
            sub = q[4:].strip()
            if not sub:
                return None
            hits = [e for e in self._entries if sub in e.used_for]
            if not hits:
                return None
            return self._to_hit(max(hits, key=lambda e: e.registered_at))
        m = _KEY_RE.search(q)
        if m:
            key = m.group(0)
            hits = self._by_used.get(key)
            if not hits:
                return None
            latest = max(hits, key=lambda e: e.registered_at)
            return self._to_hit(latest)
        best: tuple[float, LedgerEntry] | None = None
        terms = q.split()
        for entry in self._entries:
            if not entry.quote:
                continue
            quote_cov = sum(_coverage(t, entry.quote) for t in terms) / len(terms)
            file_cov = sum(_coverage(t, entry.file) for t in terms) / len(terms)
            score = quote_cov + 0.2 * file_cov
            if best is None or score > best[0]:
                best = (score, entry)
        if best is not None and best[0] >= self.min_text_score:
            return self._to_hit(best[1])
        return None

    def resolve(self, e_id: str) -> dict | None:
        """按证据号取回 hit（参数溯源 / 事件来源解析）。查无 → None。"""
        entry = self._by_id.get(str(e_id or "").strip())
        return self._to_hit(entry) if entry is not None else None

    # ------------------------------------------------------------------
    # 元信息
    # ------------------------------------------------------------------
    @property
    def count(self) -> int:
        return len(self._entries)

    @property
    def entries(self) -> list[LedgerEntry]:
        return list(self._entries)

    def known_ids(self) -> set[str]:
        """台账已占用的证据号集合（S3 自编号时跳过，杜绝撞号）。"""
        return set(self._by_id)

    def describe(self) -> str:
        return f"证据台账 {self.count} 条（{self.ledger_csv}）"

    @classmethod
    def default(cls, root: str, l1_root: str | None = None) -> "LedgerCorpus | None":
        """仓库根 → 自动装配实例；台账不存在返回 None（调用方走回退语料）。"""
        csv_path = default_ledger_path(root)
        if not os.path.isfile(csv_path):
            return None
        return cls(
            csv_path,
            l1_root=l1_root,
            snapshots_dir=os.path.join(root, _SNAPSHOTS_REL),
        )

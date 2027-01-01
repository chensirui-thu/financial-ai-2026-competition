"""L5/registry.py — 工具注册表（模块3 的 mock 注入口）

说明书 §1.2 的设计立场：**选择权在状态机，不在 LLM**——固定流程里
哪步调哪个工具是设计好的，注册表存在的意义是：
1. 统一登记 Tool 的名字/功能/参数格式（可审查、可枚举）；
2. 模块3 注入 mock 工具做全链测试（同名替换，状态代码零改动）；
3. 运行前完备性检查：状态声明要用的工具都注册齐了（缺了 fail-fast）。

本文件与业务无关（不知道"什么是硅料"）——案例解耦纪律同样适用。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

__all__ = ["ToolSpec", "ToolRegistry", "ToolMissingError"]


class ToolMissingError(Exception):
    """状态要用的工具未注册（运行前完备性检查失败——fail-fast）。"""


@dataclass(frozen=True)
class ToolSpec:
    """工具登记条目（描述性元数据 + 可调用体）。"""

    name: str                     # 如 "chain_query"
    kind: str                     # tool / skill（登记不分层，用 kind 标）
    description: str
    fn: Callable[..., Any]


class ToolRegistry:
    """name → ToolSpec。states 从 deps 里拿到的实例通常已注册备案。"""

    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        if spec.name in self._tools:
            raise ValueError(f"工具重复注册: {spec.name}")
        self._tools[spec.name] = spec

    def get(self, name: str) -> ToolSpec:
        try:
            return self._tools[name]
        except KeyError:
            raise ToolMissingError(
                f"工具未注册: {name!r}（已注册: {sorted(self._tools)}）") from None

    def require_all(self, names: list[str]) -> None:
        """运行前完备性检查：缺任何一个立即抛错（别等跑到一半）。"""
        missing = [n for n in names if n not in self._tools]
        if missing:
            raise ToolMissingError(f"以下工具未注册: {missing}")

    def names(self) -> list[str]:
        return sorted(self._tools)

"""通用字段校验与类型归一化。

``models`` 与番茄钟数据结构共用这一份：读文件时把任意 JSON 值压成合法字段，
类型不对就抛 ``DataError``（或按字段语义回退默认值）。
"""

from __future__ import annotations

import math

from app.errors import DataError


def text(value: object, label: str) -> str:
    """字符串字段：去掉首尾空白；不是字符串就报错。"""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise DataError(f"{label} 必须是字符串")
    return value.strip()


def integer(value: object, label: str, default: int = 0) -> int:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int):
        raise DataError(f"{label} 必须是整数")
    return value


def number(value: object, label: str, default: float = 0.0) -> float:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise DataError(f"{label} 必须是数字")
    return float(value)


def optional_int(value: object, label: str) -> int | None:
    """读配置字段用：类型不对就当作没写，不让一条坏字段把整份配置拦下。"""
    if value is None:
        return None
    try:
        return integer(value, label)
    except DataError:
        return None


def optional_float(value: object, label: str) -> float | None:
    if value is None:
        return None
    try:
        result = number(value, label)
    except DataError:
        return None
    if not math.isfinite(result):
        return None
    return result


def unique(items: list[str]) -> list[str]:
    """去重并保留首次出现的顺序。"""
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            result.append(item)
    return result


def string_list(value: object, label: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise DataError(f"{label} 必须是列表")
    result: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise DataError(f"{label} 的每一项都必须是字符串")
        result.append(item.strip())
    return unique(result)


def non_negative_int(value: object) -> int:
    """把上报的毫秒数 / 秒数压成非负整数；布尔与非数字按 0 处理。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    return max(0, int(value))

"""游戏数值扫描会话和内存值类型。"""

import math
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from universal_modifier.domain.models.common import new_id, utc_now


MAX_REFINEMENT_CANDIDATES = 20_000


class MemoryValueType(StrEnum):
    """定义内存扫描支持的基础数值类型。"""

    UINT8 = "uint8"
    INT16 = "int16"
    INT32 = "int32"
    INT64 = "int64"
    FLOAT = "float"
    DOUBLE = "double"


@dataclass(frozen=True, slots=True)
class ScanCandidate:
    """保存一个可能保存目标数值的内存地址和当前值。"""

    address: int
    value: int | float


@dataclass(frozen=True, slots=True)
class ScanSession:
    """保存一次扫描的目标类型、目标值和候选地址。"""

    workspace_id: str
    process_id: int
    value_type: MemoryValueType
    target_value: int | float
    candidates: tuple[ScanCandidate, ...]
    process_created_at: float | None = None
    id: str = field(default_factory=new_id)
    created_at: datetime = field(default_factory=utc_now)


def parse_memory_value(value_type: MemoryValueType, raw_value: str) -> int | float:
    """把用户输入转换为指定内存类型，返回合法数值或抛出值错误。"""
    text = raw_value.strip()
    if not text:
        raise ValueError("请输入要查找的数值")
    try:
        if value_type in (
            MemoryValueType.UINT8,
            MemoryValueType.INT16,
            MemoryValueType.INT32,
            MemoryValueType.INT64,
        ):
            value: int | float = int(text, 10)
        else:
            value = float(text)
    except ValueError:
        raise ValueError(f"“{raw_value}”不是有效的 {value_type} 数值") from None

    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("数值不能是无穷大或非数字")
    if value_type is MemoryValueType.UINT8 and not 0 <= value <= 255:
        raise ValueError("单字节数值必须在 0 到 255 之间")
    if value_type is MemoryValueType.INT16 and not -(2**15) <= value < 2**15:
        raise ValueError("16 位整数超出范围")
    if value_type is MemoryValueType.INT32 and not -(2**31) <= value < 2**31:
        raise ValueError("32 位整数超出范围")
    if value_type is MemoryValueType.INT64 and not -(2**63) <= value < 2**63:
        raise ValueError("64 位整数超出范围")
    return value

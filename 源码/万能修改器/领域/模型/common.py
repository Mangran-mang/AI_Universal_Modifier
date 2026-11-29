"""领域模型共用的标识和时间生成函数。"""

from datetime import UTC, datetime
from uuid import uuid4


def new_id() -> str:
    """生成不带连字符的唯一标识，并返回字符串。"""
    return uuid4().hex


def utc_now() -> datetime:
    """读取当前协调世界时，并返回带时区的时间对象。"""
    return datetime.now(UTC)

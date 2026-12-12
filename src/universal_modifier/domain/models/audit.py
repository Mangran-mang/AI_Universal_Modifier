"""游戏内存写入的审计事件。"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from universal_modifier.domain.models.common import utc_now


class WriteChannel(StrEnum):
    """标记一次写入是由哪条入口发起的。"""

    AI_TOOL = "ai_tool"
    LOCAL_UI = "local_ui"


@dataclass(frozen=True, slots=True)
class WriteAuditEvent:
    """记录一次内存写入请求的发起方、目标、结果和耗时。"""

    workspace_id: str
    modifier_id: str
    channel: WriteChannel
    requested_fields: tuple[str, ...]
    requested_values: str
    address_count: int
    success: bool
    detail: str
    duration_ms: int
    process_id: int | None = None
    target_description: str = "内存"
    workspace_name: str = ""
    target_path: str = ""
    backup_path: str = ""
    recorded_at: datetime = field(default_factory=utc_now)
    target_digest: str = ""
    backup_digest: str = ""

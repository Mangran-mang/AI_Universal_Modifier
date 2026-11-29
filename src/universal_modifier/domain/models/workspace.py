"""用户选中的游戏及其独立工作目录模型。"""

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from universal_modifier.domain.models.common import new_id, utc_now


@dataclass(frozen=True, slots=True)
class GameWorkspace:
    """保存游戏名称、可执行文件位置和工作目录。"""

    name: str
    executable_path: Path | None
    directory: Path
    process_id: int | None = None
    id: str = field(default_factory=new_id)
    created_at: datetime = field(default_factory=utc_now)

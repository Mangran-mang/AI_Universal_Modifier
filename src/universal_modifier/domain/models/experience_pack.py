"""按游戏分文件夹存放的可共享经验包模型。"""

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from universal_modifier.domain.models.common import new_id, utc_now
from universal_modifier.domain.models.experience import MethodKind
from universal_modifier.domain.models.game_identity import GameIdentity


@dataclass(frozen=True, slots=True)
class SharedLesson:
    """保存经验包内一条不含本机路径和进程信息的修改方法。"""

    task: str
    method_kind: MethodKind
    steps: tuple[str, ...]
    why_success: str
    tags: tuple[str, ...] = ()
    source: str = "agent"
    created_at: datetime = field(default_factory=utc_now)


@dataclass(frozen=True, slots=True)
class ExperiencePack:
    """保存一个游戏的一组共享修改经验。"""

    game: GameIdentity
    author: str
    name: str
    lessons: tuple[SharedLesson, ...]
    schema_version: int = 1
    pack_id: str = field(default_factory=new_id)
    created_at: datetime = field(default_factory=utc_now)
    checksum: str = ""


@dataclass(frozen=True, slots=True)
class StoredExperiencePack:
    """保存已读取经验包的来源文件、启用状态和兼容情况。"""

    pack: ExperiencePack
    file_path: Path
    enabled: bool


@dataclass(frozen=True, slots=True)
class ExperiencePackSummary:
    """向界面和 AI 展示经验包摘要。"""

    pack_id: str
    name: str
    author: str
    game_name: str
    lesson_count: int
    enabled: bool
    file_name: str

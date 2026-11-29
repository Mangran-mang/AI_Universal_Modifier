"""经验包文件存储的抽象端口。"""

from pathlib import Path
from typing import Protocol

from universal_modifier.domain.models.experience_pack import ExperiencePack, StoredExperiencePack
from universal_modifier.domain.models.game_identity import GameIdentity


class ExperiencePackStore(Protocol):
    """约定经验包的保存、扫描和启用状态管理方式。"""

    def save(self, pack: ExperiencePack) -> Path:
        """保存经验包和可读说明，返回主文件路径。"""
        ...

    def import_pack_file(self, source_path: Path, game: GameIdentity) -> Path:
        """校验外部经验包并复制到对应游戏目录，返回新文件路径。"""
        ...

    def game_directory(self, game: GameIdentity) -> Path:
        """返回指定游戏的经验包目录，必要时创建目录。"""
        ...

    def list_for_game(self, game: GameIdentity) -> list[StoredExperiencePack]:
        """扫描指定游戏的有效经验包，返回经验包列表。"""
        ...

    def set_enabled(self, pack_id: str, checksum: str, enabled: bool) -> None:
        """保存指定经验包的启用状态，完成后返回空。"""
        ...

    def enabled_checksums(self) -> dict[str, str]:
        """读取所有已启用经验包及校验值，返回映射字典。"""
        ...

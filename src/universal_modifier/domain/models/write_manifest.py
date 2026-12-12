"""展示给玩家的写入清单条目。"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class WriteManifestEntry:
    """保存一次写入的公开信息，用于告诉玩家改过哪些文件。"""

    recorded_at: str
    game_name: str
    event: str
    target_path: str
    backup_path: str
    fields: tuple[str, ...] = ()
    values: str = ""
    success: bool = True
    detail: str = ""
    workspace_id: str = ""
    target_digest: str = ""
    backup_digest: str = ""

    @property
    def can_restore(self) -> bool:
        return bool(
            self.success and self.workspace_id and self.target_path and self.backup_path
            and self.target_digest and self.backup_digest
        )

    @property
    def is_file_write(self) -> bool:
        """判断这条记录是否改动了磁盘文件，返回布尔值。"""
        return bool(self.target_path)

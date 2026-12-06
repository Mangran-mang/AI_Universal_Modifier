"""用户长期偏好的存储端口。"""

from typing import Protocol

from universal_modifier.domain.models.user_preference import UserPreference


class UserPreferenceStore(Protocol):
    """约定用户偏好的读取、追加和删除方式。"""

    def load(self) -> list[UserPreference]:
        """读取全部偏好，返回按创建时间正序的列表。"""
        ...

    def add(self, text: str) -> UserPreference:
        """追加一条偏好并返回记录，内容重复时返回已有记录。"""
        ...

    def remove(self, preference_id: str) -> bool:
        """按标识删除一条偏好，返回是否真的删除了。"""
        ...

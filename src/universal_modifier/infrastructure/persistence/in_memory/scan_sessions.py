"""扫描会话的内存仓库实现。"""

from universal_modifier.domain.models.memory_scan import ScanSession


class InMemoryScanSessionRepository:
    """在当前应用运行期间保存每个游戏的扫描会话。"""

    def __init__(self) -> None:
        """创建空扫描会话字典，初始化后返回空。"""
        self._sessions: dict[str, ScanSession] = {}

    def save(self, session: ScanSession) -> None:
        """保存或更新扫描会话，完成后返回空。"""
        self._sessions[session.id] = session

    def get(self, session_id: str) -> ScanSession | None:
        """按标识读取扫描会话，并返回会话或空值。"""
        return self._sessions.get(session_id)

    def latest_for_workspace(self, workspace_id: str) -> ScanSession | None:
        """返回指定游戏最近一次扫描会话，没有时返回空值。"""
        sessions = [
            session
            for session in self._sessions.values()
            if session.workspace_id == workspace_id
        ]
        if not sessions:
            return None
        sessions.sort(key=lambda item: item.created_at, reverse=True)
        return sessions[0]

    def clear_for_workspace(self, workspace_id: str) -> int:
        """清除指定游戏的全部扫描会话，返回清除数量。"""
        ids = [
            session_id
            for session_id, session in self._sessions.items()
            if session.workspace_id == workspace_id
        ]
        for session_id in ids:
            self._sessions.pop(session_id, None)
        return len(ids)

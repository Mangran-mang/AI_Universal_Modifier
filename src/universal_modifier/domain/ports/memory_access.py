"""游戏进程状态、内存读写和扫描会话的抽象端口。"""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from universal_modifier.domain.models.memory_scan import MemoryValueType, ScanCandidate, ScanSession
from universal_modifier.domain.models.workspace import GameWorkspace


@dataclass(frozen=True, slots=True)
class GameRuntimeStatus:
    """描述当前游戏是否运行以及实际进程信息。"""

    running: bool
    process_id: int | None
    process_name: str
    executable_path: Path | None
    message: str
    engine: str = "未知"
    process_created_at: float | None = None
    architecture: str = "unknown"
    executable_sha256: str = ""

    def process_key(self) -> str:
        """生成区分游戏启动实例的身份键，信息不完整时返回空字符串。"""
        if (
            self.process_id is None
            or self.process_created_at is None
            or self.executable_path is None
            or not self.executable_sha256
        ):
            return ""
        path = str(self.executable_path.resolve()).casefold()
        return (
            f"{self.process_id}|{self.process_created_at:.6f}|"
            f"{self.executable_sha256.casefold()}|{path}"
        )


class GameRuntimeProbe(Protocol):
    """约定查询游戏运行状态的方式。"""

    def inspect(self, workspace: GameWorkspace) -> GameRuntimeStatus:
        """检查游戏进程，并返回当前运行状态。"""
        ...


class ProcessMemoryAccess(Protocol):
    """约定扫描、读取和写入本地游戏进程内存的方式。"""

    def scan(
        self,
        process_id: int,
        value_type: MemoryValueType,
        value: int | float,
        max_results: int = 100,
    ) -> list[ScanCandidate]:
        """首次扫描目标值，并返回候选地址列表。"""
        ...

    def refine(
        self,
        process_id: int,
        value_type: MemoryValueType,
        value: int | float,
        addresses: Sequence[int],
    ) -> list[ScanCandidate]:
        """用新数值筛选旧候选地址，并返回剩余列表。"""
        ...

    def read(
        self,
        process_id: int,
        value_type: MemoryValueType,
        addresses: Sequence[int],
    ) -> list[ScanCandidate]:
        """读取指定地址的当前值，并返回地址和值列表。"""
        ...

    def write(
        self,
        process_id: int,
        value_type: MemoryValueType,
        addresses: Sequence[int],
        value: int | float,
    ) -> int:
        """把新数值写入全部地址，并返回成功写入的地址数。"""
        ...


class ScanSessionRepository(Protocol):
    """约定扫描会话的保存和读取方式。"""

    def save(self, session: ScanSession) -> None:
        """保存扫描会话，完成后返回空。"""
        ...

    def get(self, session_id: str) -> ScanSession | None:
        """按标识读取扫描会话，并返回会话或空值。"""
        ...

    def latest_for_workspace(self, workspace_id: str) -> ScanSession | None:
        """返回指定游戏最近一次扫描会话，没有时返回空值。"""
        ...

    def clear_for_workspace(self, workspace_id: str) -> int:
        """清除指定游戏的全部扫描会话，返回清除数量。"""
        ...

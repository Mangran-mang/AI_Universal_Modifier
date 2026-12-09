"""任务进度存储端口。"""

from typing import Protocol

from universal_modifier.domain.models.task_state import TaskState


class TaskStateStore(Protocol):
    """保存和读取单个工作区的任务进度。"""

    def load(self, workspace_id: str) -> TaskState | None:
        """读取指定工作区的任务进度，没有记录时返回空值。"""
        ...

    def save(self, state: TaskState) -> None:
        """保存任务进度，完成后返回空。"""
        ...

    def clear(self, workspace_id: str) -> None:
        """删除指定工作区的任务进度，完成后返回空。"""
        ...

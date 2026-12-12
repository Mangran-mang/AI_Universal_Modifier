"""把任务进度写入每个游戏一个 JSON 文件，供重启后接着做。"""

import json
import os
import tempfile
import re
import threading
from pathlib import Path

from universal_modifier.domain.models.task_state import TaskState

_FILE_LOCK = threading.Lock()
# 工作区标识直接进文件名，只接受安全字符，其余一律换成短哈希。
SAFE_ID_PATTERN = re.compile(r"^[0-9a-zA-Z_-]{1,64}$")
MAX_FILE_BYTES = 256 * 1024


class JsonTaskStateRepository:
    """每个工作区一个任务进度文件，读写失败时静默降级。"""

    def __init__(self, directory: Path) -> None:
        """确定进度目录并创建，初始化后返回空。"""
        self._directory = directory
        self._directory.mkdir(parents=True, exist_ok=True)

    def load(self, workspace_id: str) -> TaskState | None:
        """读取指定工作区的进度，文件缺失或损坏时返回空值。"""
        path = self._path_for(workspace_id)
        if path is None or not path.is_file():
            return None
        if path.stat().st_size > MAX_FILE_BYTES:
            path.unlink(missing_ok=True)
            return None
        with _FILE_LOCK:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                return None
        state = TaskState.from_dict(data)
        if state is None or state.workspace_id != workspace_id:
            return None
        return state

    def save(self, state: TaskState) -> None:
        """保存任务进度，无法写入时直接跳过。"""
        path = self._path_for(state.workspace_id)
        if path is None:
            return
        text = json.dumps(state.to_dict(), ensure_ascii=False)
        if len(text.encode("utf-8")) > MAX_FILE_BYTES:
            return
        with _FILE_LOCK:
            try:
                handle, name = tempfile.mkstemp(dir=path.parent)
                try:
                    with os.fdopen(handle, "w", encoding="utf-8") as stream:
                        stream.write(text)
                        stream.flush()
                        os.fsync(stream.fileno())
                    os.replace(name, path)
                finally:
                    Path(name).unlink(missing_ok=True)
            except OSError:
                return

    def clear(self, workspace_id: str) -> None:
        """删除指定工作区的进度文件，完成后返回空。"""
        path = self._path_for(workspace_id)
        if path is None:
            return
        with _FILE_LOCK:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                return

    def _path_for(self, workspace_id: str) -> Path | None:
        """把工作区标识转换为文件路径，不安全的标识返回空值。"""
        if not SAFE_ID_PATTERN.match(workspace_id):
            return None
        return self._directory / f"{workspace_id}.json"

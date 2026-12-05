"""选择并调用资源分析后端。

上层只要求「列出容器内容」「读出文本」，不关心用的是 UnityPy 还是其他工具，
新增分析器时只需要在装配处多注册一个后端。
"""

from pathlib import Path

from universal_modifier.domain.ports.analysis import AnalysisBackend

MAX_LISTED_ENTRIES = 60


class AnalysisService:
    """按文件类型挑选分析后端，并提供受限的只读操作。"""

    def __init__(self, backends: tuple[AnalysisBackend, ...] = ()) -> None:
        """注入可用的分析后端，初始化后返回空。"""
        self._backends = backends

    def available(self) -> tuple[str, ...]:
        """返回当前可用的后端标识，数据元组。"""
        return tuple(item.key for item in self._backends if item.available)

    def describe(self) -> str:
        """生成分析后端清单说明，返回可读文本。"""
        if not self._backends:
            return "当前没有可用的资源分析后端"
        lines = ["资源分析后端："]
        for backend in self._backends:
            state = "可用" if backend.available else "不可用"
            lines.append(f"- {backend.label}｜{state}｜{backend.purpose}")
        return "\n".join(lines)

    def backend_for(self, path: Path) -> AnalysisBackend | None:
        """选择能处理该文件的后端，没有时返回空值。"""
        for backend in self._backends:
            if backend.available and backend.supports(path):
                return backend
        return None

    def list_entries(self, path: Path, limit: int = MAX_LISTED_ENTRIES) -> tuple[str, ...]:
        """列出容器条目，返回路径元组。"""
        backend = self.backend_for(path)
        if backend is None:
            raise ValueError(
                "这个文件不是当前可解析的资源容器，或缺少对应的分析后端"
            )
        return backend.list_entries(path, max(1, min(limit, MAX_LISTED_ENTRIES)))

    def read_text(self, path: Path, entry: str, max_bytes: int = 262_144) -> str:
        """读取容器内的文本条目，返回内容。"""
        backend = self.backend_for(path)
        if backend is None:
            raise ValueError(
                "这个文件不是当前可解析的资源容器，或缺少对应的分析后端"
            )
        return backend.read_text_entry(path, entry, max_bytes)

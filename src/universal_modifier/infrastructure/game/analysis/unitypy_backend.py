"""用 UnityPy 解析 Unity AssetBundle 的分析后端。

只读：加载容器、列出条目、读出内嵌文本。任何写操作都不在这里做。
"""

from pathlib import Path

MAX_BUNDLE_BYTES = 512 * 1024 * 1024
TEXT_SUFFIXES = (".txt", ".json", ".lua", ".xml", ".csv", ".bytes", ".yaml")


class UnityPyBackend:
    """基于 UnityPy 的 Unity 资源容器分析后端。"""

    key = "unitypy"
    label = "UnityPy"
    purpose = "解析 Unity AssetBundle，列出并读取其中内嵌的脚本和数据表"

    @property
    def available(self) -> bool:
        """判断 UnityPy 是否已安装，返回布尔值。"""
        try:
            import UnityPy  # noqa: F401
        except ImportError:
            return False
        return True

    def supports(self, path: Path) -> bool:
        """判断文件是否是 Unity 资源容器，返回布尔值。"""
        if path.suffix.casefold() not in {".bundle", ".unity3d", ".assets"}:
            return False
        try:
            return path.is_file() and 0 < path.stat().st_size <= MAX_BUNDLE_BYTES
        except OSError:
            return False

    def list_entries(self, path: Path, limit: int = 80) -> tuple[str, ...]:
        """列出容器里的条目路径，返回结果元组。"""
        environment = self._load(path)
        if environment is None:
            raise ValueError("这个资源容器打不开，可能被加密或版本不支持")
        try:
            names = [str(name) for name in environment.container]
        except (AttributeError, TypeError):
            names = []
        names.sort()
        return tuple(names[:limit])

    def read_text_entry(
        self,
        path: Path,
        entry: str,
        max_bytes: int = 262_144,
    ) -> str:
        """读取容器内一个文本条目，返回文本内容。"""
        environment = self._load(path)
        if environment is None:
            raise ValueError("这个资源容器打不开，可能被加密或版本不支持")
        try:
            target = environment.container[entry].read()
        except (KeyError, AttributeError, TypeError):
            raise ValueError(f"容器里没有 {entry} 这个条目") from None
        raw = getattr(target, "m_Script", None)
        if raw is None:
            raw = getattr(target, "script", None)
        if raw is None:
            raise ValueError("这个条目不是文本内容，读不出来")
        if isinstance(raw, bytes):
            text = raw.decode("utf-8", errors="replace")
        else:
            text = str(raw)
        if len(text) > max_bytes:
            text = text[:max_bytes] + "\n……（内容过长，已截断）"
        return text

    def _load(self, path: Path):
        """加载资源容器，失败时返回空值。"""
        try:
            import UnityPy
        except ImportError:
            return None
        try:
            return UnityPy.load(str(path))
        except Exception:
            return None

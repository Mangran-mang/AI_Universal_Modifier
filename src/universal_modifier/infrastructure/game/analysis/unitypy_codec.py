"""用 UnityPy 读写 Unity AssetBundle 中文本条目的编解码器。"""

from pathlib import Path

COPY_SUFFIXES = frozenset({".bundle", ".unity3d", ".assets"})
MAX_CONTAINER_BYTES = 512 * 1024 * 1024


class UnityPyCodec:
    """基于 UnityPy 的 Unity 容器编解码器。"""

    key = "unitypy"
    label = "Unity AssetBundle"

    def supports(self, path: Path) -> bool:
        """判断文件是否是 Unity 容器，返回布尔值。"""
        if path.suffix.casefold() not in COPY_SUFFIXES:
            return False
        try:
            return path.is_file() and 0 < path.stat().st_size <= MAX_CONTAINER_BYTES
        except OSError:
            return False

    def read_text(self, path: Path, entry: str) -> str:
        """读出容器内一个条目的文本，返回内容。"""
        environment = self._load(path)
        try:
            target = environment.container[entry].read()
        except (KeyError, AttributeError, TypeError):
            raise ValueError(f"容器里没有 {entry} 这个条目") from None
        raw = getattr(target, "m_Script", None)
        if raw is None:
            raw = getattr(target, "script", None)
        if raw is None:
            raise ValueError("这个条目不是文本内容，无法按文本修改")
        if isinstance(raw, bytes):
            return raw.decode("utf-8", errors="replace")
        return str(raw)

    def write_text(
        self,
        source: Path,
        entry: str,
        contents: str,
        target: Path,
    ) -> None:
        """把改好文本的容器写到 target，原文件保持不变。"""
        environment = self._load(source)
        try:
            asset = environment.container[entry].read()
        except (KeyError, AttributeError, TypeError):
            raise ValueError(f"容器里没有 {entry} 这个条目") from None
        asset.m_Script = contents
        asset.save()
        packed = environment.file.save(packer="lz4")
        target.write_bytes(packed)
        # 必须用字节流复核：UnityPy 从路径加载会在 Windows 上留住文件句柄，
        # 随后 os.replace 会因为「文件正在使用」失败。
        try:
            import UnityPy
        except ImportError:
            raise ValueError("没有安装 UnityPy") from None
        restored = UnityPy.load(packed)
        written = restored.container[entry].read()
        if getattr(written, "m_Script", None) != contents:
            raise ValueError("新容器写入后复核失败，没有读到预期的内容")

    def _load(self, path: Path):
        """加载容器，失败时抛出可读错误。

        必须先读成字节再交给 UnityPy：用路径加载会在 Windows 上留住文件句柄，
        随后同一文件就无法被原子替换，表现为「另一个程序正在使用此文件」。
        """
        try:
            import UnityPy
        except ImportError:
            raise ValueError("没有安装 UnityPy，无法处理 Unity 资源容器") from None
        try:
            contents = path.read_bytes()
        except OSError as error:
            raise ValueError(f"读不到资源容器：{error}") from None
        try:
            return UnityPy.load(contents)
        except Exception:
            raise ValueError("资源容器打不开，可能被加密或版本不支持") from None

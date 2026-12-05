"""检测本机可用的外部逆向分析工具，并侦察资源容器与模组支持。

外部工具由玩家自行安装，仓库不分发。程序只负责发现它们，
并告诉模型「有这个工具可用」「它适合做什么」，不替玩家做安装决定。
"""

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

MAX_SCAN_ENTRIES = 4000
MAX_ASSET_FILES = 12
ASSET_SUFFIXES = frozenset({".bundle", ".assets", ".pak", ".unity3d", ".resS"})
MOD_DIRECTORY_NAMES = frozenset({"mods", "mod", "modexamples", "plugins"})


@dataclass(frozen=True, slots=True)
class ExternalTool:
    """描述一个可选的外部分析工具。"""

    key: str
    label: str
    purpose: str
    executable_names: tuple[str, ...]
    hint: str


EXTERNAL_TOOLS: tuple[ExternalTool, ...] = (
    ExternalTool(
        key="il2cpp_dumper",
        label="Il2CppDumper",
        purpose="导出 Unity IL2CPP 的类名和字段偏移，用于判断数值存在哪个类",
        executable_names=("Il2CppDumper.exe", "il2cppdumper"),
        hint="把 GameAssembly.dll 和 global-metadata.dat 拖进工具，产出 dump.cs 和 script.json",
    ),
    ExternalTool(
        key="unitypy",
        label="UnityPy（已内置）",
        purpose="解析和重打包 Unity AssetBundle，读取其中内嵌的脚本与数据表",
        executable_names=(),
        hint="已作为依赖安装，可直接读取 .bundle 里的 .lua.txt、.json、.assets",
    ),
    ExternalTool(
        key="repak",
        label="repak",
        purpose="解包虚幻引擎的 .pak 资源",
        executable_names=("repak.exe", "repak"),
        hint="repak list <pak> 先看内容，再 unpack 到工作目录",
    ),
    ExternalTool(
        key="unluac",
        label="unluac",
        purpose="反编译 Lua 字节码，恢复可读脚本",
        executable_names=("unluac.jar", "unluac.bat", "unluac.exe"),
        hint="java -jar unluac.jar <file.luac> 输出可读 lua",
    ),
)


def tool_directory(data_directory: Path) -> Path:
    """返回内置的外部工具存放目录。"""
    return data_directory / "外部工具"


def detect_available(data_directory: Path | None = None) -> tuple[str, ...]:
    """检测本机可用的外部分析工具，返回工具标识元组。"""
    roots: list[Path] = []
    if data_directory is not None:
        roots.append(tool_directory(data_directory))
    override = os.environ.get("AIUM_TOOLS_DIR", "").strip()
    if override:
        roots.append(Path(override))
    available: list[str] = []
    for tool in EXTERNAL_TOOLS:
        if not tool.executable_names:
            available.append(tool.key)
            continue
        if _find_in(roots, tool.executable_names) or _find_in_path(
            tool.executable_names
        ):
            available.append(tool.key)
    return tuple(available)


def describe_tools(data_directory: Path | None = None) -> str:
    """生成外部工具清单说明，返回可读文本。"""
    installed = detect_available(data_directory)
    lines = ["外部分析工具（由玩家自行安装，仓库不分发）："]
    for tool in EXTERNAL_TOOLS:
        mark = "可用" if tool.key in installed else "未安装"
        lines.append(f"- {tool.label}｜{mark}｜{tool.purpose}")
        lines.append(f"  用法：{tool.hint}")
    if data_directory is not None:
        lines.append(f"把工具放到这个目录也会被自动识别：{tool_directory(data_directory)}")
    return "\n".join(lines)


def scan_asset_containers(directory: Path) -> tuple[str, ...]:
    """在游戏目录里查找可解析的资源容器，返回相对路径元组。"""
    found: list[str] = []
    scanned = 0
    stack = [directory]
    while stack and scanned < MAX_SCAN_ENTRIES and len(found) < MAX_ASSET_FILES:
        current = stack.pop()
        try:
            entries = list(current.iterdir())
        except OSError:
            continue
        for entry in entries:
            scanned += 1
            if scanned >= MAX_SCAN_ENTRIES:
                break
            try:
                if entry.is_dir():
                    stack.append(entry)
                    continue
                if entry.suffix.casefold() not in ASSET_SUFFIXES:
                    continue
                size = entry.stat().st_size
            except OSError:
                continue
            if size == 0:
                continue
            try:
                found.append(str(entry.relative_to(directory)).replace("\\", "/"))
            except ValueError:
                continue
    found.sort()
    return tuple(found)


def detect_mod_support(directories: tuple[Path, ...]) -> bool:
    """在给定目录里查找官方模组加载器痕迹，返回布尔值。"""
    for directory in directories:
        try:
            entries = list(directory.iterdir())
        except OSError:
            continue
        for entry in entries:
            if entry.is_dir() and entry.name.casefold() in MOD_DIRECTORY_NAMES:
                return True
    return False


def _find_in(roots: list[Path], names: tuple[str, ...]) -> bool:
    """在给定目录里递归查找指定可执行文件名，返回布尔值。"""
    lowered = {name.casefold() for name in names}
    for root in roots:
        if not root.is_dir():
            continue
        scanned = 0
        stack = [root]
        while stack and scanned < MAX_SCAN_ENTRIES:
            current = stack.pop()
            try:
                entries = list(current.iterdir())
            except OSError:
                continue
            for entry in entries:
                scanned += 1
                try:
                    if entry.is_dir():
                        stack.append(entry)
                        continue
                except OSError:
                    continue
                if entry.name.casefold() in lowered:
                    return True
    return False


def _find_in_path(names: tuple[str, ...]) -> bool:
    """在系统 PATH 里查找指定可执行文件，返回布尔值。"""
    return any(shutil.which(name) for name in names)

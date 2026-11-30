"""通过 psutil 定位游戏进程并补充启动实例身份。"""

import ctypes
import os
from pathlib import Path

import psutil
from ctypes import wintypes

from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.domain.ports.memory_access import GameRuntimeStatus
from universal_modifier.infrastructure.game.locator.game_identity_inspector import (
    GameIdentityInspector,
    detect_engine_from_directory,
)
from universal_modifier.infrastructure.game.locator.main_executable import (
    is_helper_executable,
)

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
IMAGE_FILE_MACHINE_I386 = 0x014C
IMAGE_FILE_MACHINE_AMD64 = 0x8664
IMAGE_FILE_MACHINE_ARM64 = 0xAA64


def _safe_name(process: psutil.Process) -> str:
    """读取进程名，读取失败时返回空文本。"""
    try:
        return process.name()
    except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
        return ""


def is_executable_in_directory(executable: Path | None, directory: Path) -> bool:
    """判断可执行文件是否位于游戏目录，返回对应布尔值。"""
    if executable is None:
        return False
    try:
        executable.resolve().relative_to(directory.resolve())
        return True
    except (OSError, ValueError):
        return False


def detect_process_architecture(process_id: int) -> str:
    """使用 IsWow64Process2 检测目标架构，失败时返回 unknown。"""
    if os.name != "nt":
        return "unknown"
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, process_id)
    if not handle:
        return "unknown"
    try:
        function = getattr(kernel32, "IsWow64Process2", None)
        if function is None:
            return "unknown"
        function.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(wintypes.USHORT),
            ctypes.POINTER(wintypes.USHORT),
        ]
        function.restype = wintypes.BOOL
        process_machine = wintypes.USHORT(0)
        native_machine = wintypes.USHORT(0)
        if not function(handle, ctypes.byref(process_machine), ctypes.byref(native_machine)):
            return "unknown"
        machine = process_machine.value or native_machine.value
        return {
            IMAGE_FILE_MACHINE_I386: "x86",
            IMAGE_FILE_MACHINE_AMD64: "x64",
            IMAGE_FILE_MACHINE_ARM64: "arm64",
        }.get(machine, "unknown")
    except (AttributeError, OSError):
        return "unknown"
    finally:
        kernel32.CloseHandle(handle)


class PsutilGameRuntime:
    """按游戏目录查找进程并提供 PID、创建时间、架构和指纹。"""

    def __init__(self, identity_inspector: GameIdentityInspector | None = None) -> None:
        """注入游戏指纹检查器，初始化后返回空。"""
        self._identity_inspector = identity_inspector or GameIdentityInspector()
        self._architecture_cache: dict[tuple[int, float], str] = {}

    def inspect(self, workspace: GameWorkspace) -> GameRuntimeStatus:
        """检查游戏状态，返回属于所选目录的当前进程身份。"""
        candidates: list[psutil.Process] = []
        if workspace.process_id is not None:
            try:
                process = psutil.Process(workspace.process_id)
                executable = Path(process.exe()) if process.exe() else None
                if process.is_running() and is_executable_in_directory(
                    executable, workspace.directory
                ):
                    candidates.append(process)
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                pass

        for process in psutil.process_iter(attrs=["pid", "name", "exe"]):
            if process.pid == workspace.process_id:
                continue
            try:
                executable = Path(process.info["exe"]) if process.info["exe"] else None
                if is_executable_in_directory(executable, workspace.directory):
                    candidates.append(process)
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue

        if not candidates:
            return GameRuntimeStatus(
                running=False,
                process_id=None,
                process_name="",
                executable_path=None,
                message="没有找到正在运行的游戏，请先启动游戏并进入一局",
                engine="未知",
            )

        main_candidates = [
            item for item in candidates if not is_helper_executable(_safe_name(item))
        ]
        if not main_candidates:
            return GameRuntimeStatus(
                running=False,
                process_id=None,
                process_name="",
                executable_path=None,
                message=(
                    "只找到崩溃上报或运行辅助进程，没有找到游戏本体。"
                    "请确认游戏窗口已经打开；如果确实开着，请改用“选择进程”直接指定游戏主程序"
                ),
                engine="未知",
            )

        process = min(
            main_candidates,
            key=lambda item: self._candidate_rank(item, workspace),
        )
        try:
            executable = Path(process.exe()) if process.exe() else None
            if not is_executable_in_directory(executable, workspace.directory):
                raise ValueError("游戏进程不属于所选目录")
            name = process.name()
            pid = process.pid
            created_at = float(process.create_time())
        except ValueError:
            raise
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            return GameRuntimeStatus(
                running=False,
                process_id=None,
                process_name="",
                executable_path=None,
                message="游戏进程已经退出或没有权限读取，请重新启动",
                engine="未知",
            )

        executable_sha256 = ""
        try:
            if executable is not None:
                identity = self._identity_inspector.inspect_executable(
                    executable, workspace.directory
                )
                executable_sha256 = identity.executable_sha256
                engine = identity.engine
            else:
                engine = "未知"
        except (OSError, RuntimeError, ValueError):
            engine = detect_engine_from_directory(
                executable or workspace.executable_path or workspace.directory / "game.exe",
                workspace.directory,
            )
        cache_key = (pid, created_at)
        architecture = self._architecture_cache.get(cache_key)
        if architecture is None:
            architecture = detect_process_architecture(pid)
            self._architecture_cache[cache_key] = architecture
        return GameRuntimeStatus(
            running=True,
            process_id=pid,
            process_name=name,
            executable_path=executable,
            message="游戏正在运行",
            engine=engine,
            process_created_at=created_at,
            architecture=architecture,
            executable_sha256=executable_sha256,
        )

    def _candidate_rank(self, process: psutil.Process, workspace: GameWorkspace) -> int:
        """按主程序匹配和工作区进程号排序候选，返回优先级数字。"""
        try:
            executable = Path(process.exe()) if process.exe() else None
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            return 3
        if workspace.executable_path is not None and executable is not None:
            try:
                if executable.resolve() == workspace.executable_path.resolve():
                    return 0
            except OSError:
                pass
        if process.pid == workspace.process_id:
            return 1
        return 2

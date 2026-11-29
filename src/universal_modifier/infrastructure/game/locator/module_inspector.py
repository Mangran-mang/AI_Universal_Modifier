"""使用 Windows 进程模块 API 获取模块基址和映射范围。"""

import ctypes
import os
from ctypes import wintypes
from pathlib import Path

from universal_modifier.domain.models.locator import ModuleSnapshot
from universal_modifier.infrastructure.game.memory.windows_memory import open_process

LIST_MODULES_ALL = 0x03


class MODULEINFO(ctypes.Structure):
    """保存 GetModuleInformation 返回的模块映射信息。"""

    _fields_ = [
        ("lpBaseOfDll", ctypes.c_void_p),
        ("SizeOfImage", wintypes.DWORD),
        ("EntryPoint", ctypes.c_void_p),
    ]


class WindowsModuleInspector:
    """枚举目标进程中的 EXE 和 DLL 模块快照。"""

    def list_modules(self, process_id: int) -> tuple[ModuleSnapshot, ...]:
        """枚举全部已加载模块，返回名称、路径、基址和大小元组。"""
        if os.name != "nt":
            raise RuntimeError("模块检查目前只支持 Windows")
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        self._configure_functions(psapi)
        with open_process(process_id) as handle:
            modules = self._enum_modules(psapi, handle)
            snapshots: list[ModuleSnapshot] = []
            for module in modules:
                info = MODULEINFO()
                if not psapi.GetModuleInformation(
                    handle,
                    module,
                    ctypes.byref(info),
                    ctypes.sizeof(info),
                ):
                    continue
                base_address = int(info.lpBaseOfDll or 0)
                size = int(info.SizeOfImage)
                if base_address <= 0 or size <= 0:
                    continue
                name = self._module_name(psapi, handle, module)
                path = self._module_path(psapi, handle, module)
                if not name and path:
                    name = Path(path).name
                if name:
                    snapshots.append(
                        ModuleSnapshot(
                            name=name,
                            path=path,
                            base_address=base_address,
                            size=size,
                        )
                    )
        return tuple(snapshots)

    def find_containing(
        self,
        process_id: int,
        address: int,
    ) -> ModuleSnapshot | None:
        """查找包含指定地址的模块，未找到时返回空值。"""
        for module in self.list_modules(process_id):
            if module.contains(address):
                return module
        return None

    def find_by_name(
        self,
        process_id: int,
        module_name: str,
    ) -> ModuleSnapshot | None:
        """按不区分大小写的文件名查找模块，未找到时返回空值。"""
        normalized = module_name.casefold()
        for module in self.list_modules(process_id):
            if module.name.casefold() == normalized:
                return module
        return None

    def _configure_functions(self, psapi: ctypes.CDLL) -> None:
        """配置 psapi 函数参数和返回类型，完成后返回空。"""
        psapi.EnumProcessModulesEx.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(ctypes.c_void_p),
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
            wintypes.DWORD,
        ]
        psapi.EnumProcessModulesEx.restype = wintypes.BOOL
        psapi.GetModuleInformation.argtypes = [
            wintypes.HANDLE,
            ctypes.c_void_p,
            ctypes.POINTER(MODULEINFO),
            wintypes.DWORD,
        ]
        psapi.GetModuleInformation.restype = wintypes.BOOL
        psapi.GetModuleBaseNameW.argtypes = [
            wintypes.HANDLE,
            ctypes.c_void_p,
            wintypes.LPWSTR,
            wintypes.DWORD,
        ]
        psapi.GetModuleBaseNameW.restype = wintypes.DWORD
        psapi.GetModuleFileNameExW.argtypes = [
            wintypes.HANDLE,
            ctypes.c_void_p,
            wintypes.LPWSTR,
            wintypes.DWORD,
        ]
        psapi.GetModuleFileNameExW.restype = wintypes.DWORD

    def _enum_modules(
        self,
        psapi: ctypes.CDLL,
        handle: int,
    ) -> list[ctypes.c_void_p]:
        """读取进程模块句柄数组，返回模块句柄列表。"""
        capacity = 256
        for _attempt in range(4):
            array = (ctypes.c_void_p * capacity)()
            needed = wintypes.DWORD(0)
            success = psapi.EnumProcessModulesEx(
                handle,
                array,
                ctypes.sizeof(array),
                ctypes.byref(needed),
                LIST_MODULES_ALL,
            )
            if not success:
                error_code = ctypes.get_last_error()
                raise RuntimeError(f"无法枚举游戏模块（错误码 {error_code}）")
            count = needed.value // ctypes.sizeof(ctypes.c_void_p)
            if count <= capacity:
                return [array[index] for index in range(count)]
            capacity = count + 16
        raise RuntimeError("游戏模块数量变化过快，请稍后重试")

    def _module_name(
        self,
        psapi: ctypes.CDLL,
        handle: int,
        module: ctypes.c_void_p,
    ) -> str:
        """读取模块短文件名，失败时返回空字符串。"""
        buffer = ctypes.create_unicode_buffer(260)
        length = psapi.GetModuleBaseNameW(handle, module, buffer, len(buffer))
        return buffer.value[:length] if length else ""

    def _module_path(
        self,
        psapi: ctypes.CDLL,
        handle: int,
        module: ctypes.c_void_p,
    ) -> str:
        """读取模块完整路径，失败时返回空字符串。"""
        buffer = ctypes.create_unicode_buffer(32768)
        length = psapi.GetModuleFileNameExW(handle, module, buffer, len(buffer))
        return buffer.value[:length] if length else ""

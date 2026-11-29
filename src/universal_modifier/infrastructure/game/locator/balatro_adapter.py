"""把小丑牌 LuaJIT 表定位包装成统一的游戏适配器。"""

from universal_modifier.domain.models.game_adapter import (
    AdapterFieldCapability,
    AdapterSupport,
    GameAdapterDescriptor,
)
from universal_modifier.domain.models.memory_scan import MemoryValueType
from universal_modifier.infrastructure.game.locator.balatro_lua import BalatroLuaAdapter

BALATRO_DESCRIPTOR = GameAdapterDescriptor(
    adapter_id="balatro_lua",
    display_name="小丑牌 Lua 表定位",
    executable_names=("Balatro.exe",),
    fields=(
        AdapterFieldCapability(
            field_key="dollars",
            label="金币",
            memory_type=MemoryValueType.DOUBLE,
            path=("G", "GAME", "dollars"),
            aliases=("money", "gold", "coins", "金钱"),
        ),
        AdapterFieldCapability(
            field_key="hands_left",
            label="剩余出牌次数",
            memory_type=MemoryValueType.DOUBLE,
            path=("G", "GAME", "current_round", "hands_left"),
            aliases=("hands", "出牌次数"),
        ),
        AdapterFieldCapability(
            field_key="discards_left",
            label="剩余弃牌次数",
            memory_type=MemoryValueType.DOUBLE,
            path=("G", "GAME", "current_round", "discards_left"),
            aliases=("discards", "弃牌次数"),
        ),
    ),
    # 尚未在真实小丑牌进程完成验收，因此不声明任何已验证版本。
    verified_fingerprints=(),
)


class BalatroGameAdapter:
    """通过 LuaJIT 全局表链定位小丑牌对局字段。"""

    def __init__(self, lua: BalatroLuaAdapter | None = None) -> None:
        """注入 Lua 定位实现，未提供时创建默认实例。"""
        self._lua = lua or BalatroLuaAdapter()

    @property
    def descriptor(self) -> GameAdapterDescriptor:
        """返回小丑牌适配器的能力声明。"""
        return BALATRO_DESCRIPTOR

    def support(
        self,
        executable_name: str,
        executable_sha256: str = "",
    ) -> AdapterSupport:
        """判断当前小丑牌安装是否属于已验证版本，返回支持程度。"""
        if not BALATRO_DESCRIPTOR.matches_executable(executable_name):
            return AdapterSupport.UNSUPPORTED
        if not BALATRO_DESCRIPTOR.verified_fingerprints:
            return AdapterSupport.UNVERIFIED_VERSION
        fingerprint = executable_sha256.strip().casefold()
        if fingerprint and fingerprint in {
            item.casefold() for item in BALATRO_DESCRIPTOR.verified_fingerprints
        }:
            return AdapterSupport.SUPPORTED
        return AdapterSupport.UNSUPPORTED

    def locate(self, process_id: int, path: tuple[str, ...]) -> int:
        """按表路径定位当前对局字段，失败时抛出值错误。"""
        if not path:
            raise ValueError("适配器定位路径不能为空")
        addresses = self._lua.locate_fields(process_id)
        target = addresses.get(path[-1])
        if target is None:
            raise ValueError(f"小丑牌适配器不支持字段 {path[-1]}")
        return target

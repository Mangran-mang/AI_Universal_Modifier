"""供右侧界面动态生成控件的声明式修改器模型。"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Mapping

from universal_modifier.domain.models.common import new_id, utc_now
from universal_modifier.domain.models.locator import LocatorCandidate
from universal_modifier.domain.models.memory_scan import MemoryValueType

ModifierScalar = int | float | bool | str


class ModifierValueType(StrEnum):
    """定义修改器输入框支持的数据类型。"""

    INTEGER = "integer"
    FLOAT = "float"
    BOOLEAN = "boolean"
    STRING = "string"


class PersistenceStatus(StrEnum):
    """描述修改器定位规则当前允许使用的范围。"""

    TEMPORARY = "temporary"
    CANDIDATE = "candidate"
    VERIFYING = "verifying"
    STABLE = "stable"
    EXPIRED = "expired"


class EffectStatus(StrEnum):
    UNVERIFIED = "unverified"
    CONFIRMED = "confirmed"
    INEFFECTIVE = "ineffective"


@dataclass(frozen=True, slots=True)
class ModifierField:
    """描述一个修改项的显示名称、数据类型和取值范围。"""

    key: str
    label: str
    value_type: ModifierValueType
    description: str = ""
    minimum: int | float | None = None
    maximum: int | float | None = None

    def validate(self, value: ModifierScalar) -> None:
        """校验单个修改值，合法时返回空，非法时抛出值错误。"""
        expected_type = {
            ModifierValueType.INTEGER: int,
            ModifierValueType.FLOAT: (int, float),
            ModifierValueType.BOOLEAN: bool,
            ModifierValueType.STRING: str,
        }[self.value_type]
        numeric_types = {ModifierValueType.INTEGER, ModifierValueType.FLOAT}

        if self.value_type in numeric_types and isinstance(value, bool):
            raise ValueError(f"{self.key} 必须是数字，不能是布尔值")
        if not isinstance(value, expected_type):
            raise ValueError(f"{self.key} 与要求的类型 {self.value_type} 不一致")
        if self.minimum is not None and isinstance(value, (int, float)) and value < self.minimum:
            raise ValueError(f"{self.key} 不能小于 {self.minimum}")
        if self.maximum is not None and isinstance(value, (int, float)) and value > self.maximum:
            raise ValueError(f"{self.key} 不能大于 {self.maximum}")


@dataclass(frozen=True, slots=True)
class ModifierBinding:
    """把一个界面字段绑定到游戏进程中的内存地址。"""

    field_key: str
    addresses: tuple[int, ...]
    memory_type: MemoryValueType
    candidates: tuple[LocatorCandidate, ...] = ()


@dataclass(frozen=True, slots=True)
class ModifierDefinition:
    """保存一个游戏的修改器字段和对应内存地址。"""

    workspace_id: str
    name: str
    fields: tuple[ModifierField, ...]
    bindings: tuple[ModifierBinding, ...] = ()
    process_id: int | None = None
    process_created_at: float | None = None
    executable_path: str = ""
    executable_sha256: str = ""
    persistence_status: PersistenceStatus = PersistenceStatus.TEMPORARY
    origin_process_key: str = ""
    verified_processes: tuple[str, ...] = ()
    last_error: str = ""
    id: str = field(default_factory=new_id)
    created_at: datetime = field(default_factory=utc_now)
    effect_status: EffectStatus = EffectStatus.UNVERIFIED

    @property
    def validation_runs(self) -> int:
        """统计已通过的独立游戏进程数量，返回验证次数。"""
        return len(self.verified_processes)

    def persistence_text(self) -> str:
        """生成普通用户可理解的持久化状态，返回简短中文说明。"""
        if self.persistence_status is PersistenceStatus.STABLE:
            return f"持久可用 · 已通过 {self.validation_runs} 次重启验证"
        if self.persistence_status is PersistenceStatus.VERIFYING:
            return "等待重启验证 1/2"
        if self.persistence_status is PersistenceStatus.CANDIDATE:
            return "等待重启验证 0/2"
        if self.persistence_status is PersistenceStatus.EXPIRED:
            return "已失效 · 请重新制作"
        return "仅当前游戏进程有效"

    def validate_values(self, values: Mapping[str, ModifierScalar]) -> None:
        """校验全部修改值，合法时返回空，缺项或类型错误时抛出异常。"""
        expected_keys = {item.key for item in self.fields}
        missing_keys = expected_keys - values.keys()
        if missing_keys:
            raise ValueError(f"缺少修改项：{sorted(missing_keys)}")
        self.validate_partial_values(values)

    def validate_partial_values(self, values: Mapping[str, ModifierScalar]) -> None:
        """校验用户选择的部分修改值，合法时返回空，错误时抛出异常。"""
        if not values:
            raise ValueError("请至少填写一个要修改的数值")
        field_map = {item.key: item for item in self.fields}
        unknown_keys = values.keys() - field_map.keys()
        if unknown_keys:
            raise ValueError(f"包含未知修改项：{sorted(unknown_keys)}")
        for key, value in values.items():
            field_map[key].validate(value)

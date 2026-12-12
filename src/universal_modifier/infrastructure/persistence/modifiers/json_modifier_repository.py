"""按工作区把修改器及定位规则原子写入本地 JSON 文件。"""

import json
import os
import re
import threading
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

from universal_modifier.domain.models.locator import (
    MAX_USER_ADDRESS,
    LocatorCandidate,
    locator_from_dict,
    locator_to_dict,
)
from universal_modifier.domain.models.memory_scan import MemoryValueType
from universal_modifier.domain.models.modifier import (
    EffectStatus,
    ModifierBinding,
    ModifierDefinition,
    ModifierField,
    ModifierValueType,
    PersistenceStatus,
)
from universal_modifier.domain.models.workspace import GameWorkspace

_FILE_LOCK = threading.Lock()
SCHEMA_VERSION = 1
MAX_MODIFIERS = 100
MAX_FILE_BYTES = 4 * 1024 * 1024


class JsonModifierRepository:
    """使用稳定工作区身份保存和恢复一个游戏的修改器。"""

    def __init__(self, data_directory: Path, workspace: GameWorkspace) -> None:
        """确定当前工作区存档路径并创建目录，初始化后返回空。"""
        self._workspace = workspace
        safe_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", workspace.name).strip(" .")
        safe_name = (safe_name or "未命名游戏")[:40]
        data_directory.mkdir(parents=True, exist_ok=True)
        self._path = data_directory / f"{safe_name}__{workspace.id[:8]}.json"
        # 会话显示名可修改。按完整工作区标识找回重命名前的存档。
        if not self._path.exists():
            for previous in data_directory.glob(f"*__{workspace.id[:8]}.json"):
                try:
                    if previous.stat().st_size > MAX_FILE_BYTES:
                        continue
                    data = json.loads(previous.read_text(encoding="utf-8"))
                    if isinstance(data, dict) and data.get("workspace_id") == workspace.id:
                        self._path = previous
                        break
                except (OSError, ValueError):
                    continue

    @property
    def path(self) -> Path:
        """返回当前工作区的修改器存档路径。"""
        return self._path

    def save(self, modifier: ModifierDefinition) -> None:
        """新增或替换一个修改器并原子写盘，完成后返回空。"""
        if modifier.workspace_id != self._workspace.id:
            raise ValueError("不能把其他游戏的修改器写入当前存档")
        with _FILE_LOCK:
            document = self._read_document(strict=True)
            raw_modifiers = document["modifiers"]
            serialized = self._definition_to_dict(modifier)
            replaced = False
            for index, item in enumerate(raw_modifiers):
                if isinstance(item, dict) and item.get("id") == modifier.id:
                    raw_modifiers[index] = serialized
                    replaced = True
                    break
            if not replaced:
                raw_modifiers.append(serialized)
            document["modifiers"] = raw_modifiers[-MAX_MODIFIERS:]
            self._atomic_write(document)

    def get(self, modifier_id: str) -> ModifierDefinition | None:
        """读取当前工作区内指定修改器，不存在或损坏时返回空值。"""
        for modifier in self.list_for_workspace(self._workspace.id):
            if modifier.id == modifier_id:
                return modifier
        return None

    def list_for_workspace(self, workspace_id: str) -> list[ModifierDefinition]:
        """读取当前工作区全部有效修改器，跳过单条损坏记录。"""
        if workspace_id != self._workspace.id:
            return []
        with _FILE_LOCK:
            document = self._read_document(strict=False)
            raw_modifiers = list(document["modifiers"])
        modifiers: list[ModifierDefinition] = []
        for item in raw_modifiers:
            try:
                modifiers.append(self._definition_from_dict(item))
            except (KeyError, TypeError, ValueError):
                continue
        return modifiers

    def delete(self, workspace_id: str, modifier_id: str) -> bool:
        if workspace_id != self._workspace.id:
            return False
        with _FILE_LOCK:
            document = self._read_document(strict=True)
            for index, item in enumerate(document["modifiers"]):
                if isinstance(item, dict) and item.get("id") == modifier_id:
                    del document["modifiers"][index]
                    self._atomic_write(document)
                    return True
        return False

    def reset_for_new_run(self, workspace_id: str) -> int:
        """删除临时项并清空持久项运行地址，返回删除的临时项数量。"""
        if workspace_id != self._workspace.id:
            return 0
        removed = 0
        with _FILE_LOCK:
            document = self._read_document(strict=True)
            updated: list[dict[str, Any]] = []
            for item in document["modifiers"]:
                try:
                    modifier = self._definition_from_dict(item)
                except (KeyError, TypeError, ValueError):
                    if isinstance(item, dict):
                        updated.append(item)
                    continue
                if modifier.persistence_status is PersistenceStatus.TEMPORARY:
                    removed += 1
                    continue
                bindings = tuple(
                    replace(binding, addresses=()) for binding in modifier.bindings
                )
                updated.append(
                    self._definition_to_dict(
                        replace(
                            modifier,
                            process_id=None,
                            process_created_at=None,
                            bindings=bindings,
                        )
                    )
                )
            document["modifiers"] = updated
            self._atomic_write(document)
        return removed

    def _read_document(self, strict: bool) -> dict[str, Any]:
        """读取并校验存档外层结构，返回可变文档字典。"""
        empty: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "workspace_id": self._workspace.id,
            "modifiers": [],
        }
        if not self._path.exists():
            return empty
        try:
            if self._path.stat().st_size > MAX_FILE_BYTES:
                raise ValueError("修改器存档超过大小限制")
            data = json.loads(self._path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("修改器存档不是对象")
            if data.get("schema_version") != SCHEMA_VERSION:
                raise ValueError("修改器存档版本不受支持")
            if data.get("workspace_id") != self._workspace.id:
                raise ValueError("修改器存档的工作区不匹配")
            if not isinstance(data.get("modifiers"), list):
                raise ValueError("修改器列表格式错误")
            return data
        except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as error:
            if strict:
                raise RuntimeError(f"修改器存档无法读取，已停止覆盖原文件：{error}") from error
            return empty

    def _definition_to_dict(self, modifier: ModifierDefinition) -> dict[str, Any]:
        """把修改器聚合转换为字典，返回完整可序列化记录。"""
        return {
            "id": modifier.id,
            "workspace_id": modifier.workspace_id,
            "name": modifier.name,
            "process_id": modifier.process_id,
            "process_created_at": modifier.process_created_at,
            "executable_path": modifier.executable_path,
            "executable_sha256": modifier.executable_sha256,
            "persistence_status": modifier.persistence_status.value,
            "effect_status": modifier.effect_status.value,
            "origin_process_key": modifier.origin_process_key,
            "verified_processes": list(modifier.verified_processes),
            "last_error": modifier.last_error,
            "created_at": modifier.created_at.isoformat(),
            "fields": [
                {
                    "key": item.key,
                    "label": item.label,
                    "value_type": item.value_type.value,
                    "description": item.description,
                    "minimum": item.minimum,
                    "maximum": item.maximum,
                }
                for item in modifier.fields
            ],
            "bindings": [
                {
                    "field_key": binding.field_key,
                    "memory_type": binding.memory_type.value,
                    "addresses": list(binding.addresses),
                    "candidates": [
                        {
                            "address": candidate.address,
                            "locators": [
                                locator_to_dict(locator) for locator in candidate.locators
                            ],
                        }
                        for candidate in binding.candidates
                    ],
                }
                for binding in modifier.bindings
            ],
        }

    def _definition_from_dict(self, data: object) -> ModifierDefinition:
        """从字典严格还原修改器，格式错误时抛出值错误。"""
        if not isinstance(data, dict):
            raise ValueError("修改器记录必须是对象")
        if str(data.get("workspace_id")) != self._workspace.id:
            raise ValueError("修改器工作区不匹配")
        raw_fields = data.get("fields")
        raw_bindings = data.get("bindings")
        if not isinstance(raw_fields, list) or not isinstance(raw_bindings, list):
            raise ValueError("修改器字段或绑定格式错误")
        fields = tuple(self._field_from_dict(item) for item in raw_fields)
        field_keys = {item.key for item in fields}
        bindings = tuple(self._binding_from_dict(item) for item in raw_bindings)
        if any(binding.field_key not in field_keys for binding in bindings):
            raise ValueError("修改器绑定引用了不存在的字段")
        process_id = self._optional_int(data.get("process_id"), "进程号")
        created_value = data.get("process_created_at")
        process_created_at = (
            self._optional_float(created_value, "进程创建时间")
            if created_value is not None
            else None
        )
        executable_sha256 = str(data.get("executable_sha256", ""))
        if executable_sha256 and not re.fullmatch(r"[0-9a-fA-F]{64}", executable_sha256):
            raise ValueError("游戏指纹格式错误")
        verified = data.get("verified_processes", [])
        if not isinstance(verified, list) or len(verified) > 64:
            raise ValueError("验证历史格式错误")
        modifier_id = str(data.get("id", "")).strip()
        name = str(data.get("name", "")).strip()
        if not modifier_id or not name:
            raise ValueError("修改器标识或名称为空")
        origin_process_key = str(data.get("origin_process_key", ""))[:4096]
        unique_verified: list[str] = []
        for item in verified:
            token = str(item)[:4096]
            if token and token != origin_process_key and token not in unique_verified:
                unique_verified.append(token)
        identity_complete = bool(
            process_id is not None
            and process_created_at is not None
            and executable_sha256
        )
        safe_bindings = (
            bindings
            if identity_complete
            else tuple(replace(binding, addresses=()) for binding in bindings)
        )
        definition = ModifierDefinition(
            id=modifier_id[:128],
            workspace_id=self._workspace.id,
            name=name[:120],
            fields=fields,
            bindings=safe_bindings,
            process_id=process_id,
            process_created_at=process_created_at,
            executable_path=str(data.get("executable_path", ""))[:4096],
            executable_sha256=executable_sha256.casefold(),
            persistence_status=PersistenceStatus(str(data.get("persistence_status", "temporary"))),
            effect_status=EffectStatus(str(data.get("effect_status", "unverified"))),
            origin_process_key=origin_process_key,
            verified_processes=tuple(unique_verified),
            last_error=str(data.get("last_error", ""))[:1000],
            created_at=datetime.fromisoformat(str(data["created_at"])),
        )
        return replace(
            definition,
            persistence_status=self._safe_status(definition),
        )

    def _safe_status(self, definition: ModifierDefinition) -> PersistenceStatus:
        """按实际验证次数和规则完整性降级状态，返回可信持久化状态。"""
        status = definition.persistence_status
        if status is PersistenceStatus.TEMPORARY:
            return status
        if status is PersistenceStatus.EXPIRED:
            return status
        complete = bool(
            definition.executable_sha256
            and definition.origin_process_key
            and definition.bindings
            and all(
                binding.candidates
                and all(candidate.locators for candidate in binding.candidates)
                for binding in definition.bindings
            )
        )
        if not complete:
            return PersistenceStatus.TEMPORARY
        runs = definition.validation_runs
        if status is PersistenceStatus.STABLE and runs < 2:
            return (
                PersistenceStatus.VERIFYING
                if runs == 1
                else PersistenceStatus.CANDIDATE
            )
        if status is PersistenceStatus.VERIFYING and runs < 1:
            return PersistenceStatus.CANDIDATE
        return status

    def _field_from_dict(self, data: object) -> ModifierField:
        """从字典还原字段定义，返回修改器字段。"""
        if not isinstance(data, dict):
            raise ValueError("字段记录必须是对象")
        key = str(data.get("key", "")).strip()
        label = str(data.get("label", "")).strip()
        if not key or not label:
            raise ValueError("字段标识或名称为空")
        minimum = data.get("minimum")
        maximum = data.get("maximum")
        for value in (minimum, maximum):
            if value is not None and (
                isinstance(value, bool) or not isinstance(value, (int, float))
            ):
                raise ValueError("字段范围必须是数字")
        return ModifierField(
            key=key[:120],
            label=label[:120],
            value_type=ModifierValueType(str(data.get("value_type"))),
            description=str(data.get("description", ""))[:1000],
            minimum=minimum,
            maximum=maximum,
        )

    def _binding_from_dict(self, data: object) -> ModifierBinding:
        """从字典还原字段绑定和定位候选，返回内存绑定。"""
        if not isinstance(data, dict):
            raise ValueError("绑定记录必须是对象")
        addresses = self._address_list(data.get("addresses", []))
        raw_candidates = data.get("candidates", [])
        if not isinstance(raw_candidates, list):
            raise ValueError("定位候选格式错误")
        candidates: list[LocatorCandidate] = []
        for item in raw_candidates:
            if not isinstance(item, dict) or not isinstance(item.get("locators"), list):
                raise ValueError("定位候选记录格式错误")
            address = self._address(item.get("address"))
            locators = tuple(locator_from_dict(locator) for locator in item["locators"])
            candidates.append(LocatorCandidate(address=address, locators=locators))
        return ModifierBinding(
            field_key=str(data.get("field_key", "")).strip(),
            memory_type=MemoryValueType(str(data.get("memory_type"))),
            addresses=addresses,
            candidates=tuple(candidates),
        )

    def _address_list(self, value: object) -> tuple[int, ...]:
        """校验地址数组，返回地址元组。"""
        if not isinstance(value, list):
            raise ValueError("地址列表格式错误")
        return tuple(self._address(item) for item in value)

    def _address(self, value: object) -> int:
        """校验单个用户空间地址，返回正整数。"""
        parsed = self._optional_int(value, "内存地址")
        if parsed is None or not 0 < parsed <= MAX_USER_ADDRESS:
            raise ValueError("内存地址超出范围")
        return parsed

    def _optional_int(self, value: object, label: str) -> int | None:
        """读取可空整数并排除布尔值，返回整数或空值。"""
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{label}必须是整数")
        return value

    def _optional_float(self, value: object, label: str) -> float:
        """读取有限浮点数并排除布尔值，返回浮点数值。"""
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{label}必须是数字")
        parsed = float(value)
        if parsed <= 0:
            raise ValueError(f"{label}必须大于零")
        return parsed

    def _atomic_write(self, document: dict[str, Any]) -> None:
        """通过临时文件和替换操作原子写入文档，完成后返回空。"""
        temporary = self._path.with_name(self._path.name + ".tmp")
        payload = json.dumps(
            document,
            ensure_ascii=False,
            indent=2,
            allow_nan=False,
        )
        temporary.write_text(payload, encoding="utf-8")
        os.replace(temporary, self._path)

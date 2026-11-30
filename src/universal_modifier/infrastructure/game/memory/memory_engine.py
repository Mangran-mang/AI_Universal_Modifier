"""校验游戏身份、重新解析地址并把数值写入游戏内存。"""

import time
from pathlib import Path
from typing import Mapping

from universal_modifier.domain.models.audit import WriteAuditEvent, WriteChannel
from universal_modifier.domain.models.locator import LocatorCandidate
from universal_modifier.domain.models.memory_scan import parse_memory_value
from universal_modifier.domain.models.modifier import (
    ModifierBinding,
    ModifierDefinition,
    ModifierScalar,
    PersistenceStatus,
)
from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.domain.ports.audit import WriteAuditLog
from universal_modifier.domain.ports.locator import AddressLocatorProvider
from universal_modifier.domain.ports.memory_access import GameRuntimeProbe, GameRuntimeStatus, ProcessMemoryAccess
from universal_modifier.domain.ports.modifier import ModificationResult
from universal_modifier.infrastructure.game.memory.windows_memory import values_close


def runtime_matches_modifier(
    status: GameRuntimeStatus,
    modifier: ModifierDefinition,
) -> bool:
    """判断当前进程是否仍是修改器创建或验证时的实例，返回布尔值。"""
    if modifier.process_id is None or status.process_id != modifier.process_id:
        return False
    if modifier.process_created_at is not None:
        if status.process_created_at is None:
            return False
        if abs(status.process_created_at - modifier.process_created_at) > 0.01:
            return False
    if modifier.executable_path:
        if status.executable_path is None:
            return False
        if str(status.executable_path.resolve()).casefold() != str(
            Path(modifier.executable_path).resolve()
        ).casefold():
            return False
    if modifier.executable_sha256:
        if status.executable_sha256.casefold() != modifier.executable_sha256.casefold():
            return False
    return True


def game_fingerprint_matches(
    status: GameRuntimeStatus,
    modifier: ModifierDefinition,
) -> bool:
    """判断当前游戏版本是否与修改器记录一致，返回布尔值。"""
    if not modifier.executable_sha256:
        return True
    return bool(status.executable_sha256) and (
        status.executable_sha256.casefold() == modifier.executable_sha256.casefold()
    )


def resolve_bindings(
    process_id: int,
    bindings: tuple[ModifierBinding, ...],
    provider: AddressLocatorProvider,
    fields: tuple[str, ...],
) -> tuple[ModifierBinding, ...]:
    """为需要写入的字段解析全部候选，返回替换地址后的绑定。"""
    resolved_bindings: list[ModifierBinding] = []
    for binding in bindings:
        if binding.field_key not in fields:
            resolved_bindings.append(binding)
            continue
        if not binding.candidates:
            raise ValueError("这个修改器还没有可用于重启后恢复的定位规则")
        addresses: list[int] = []
        errors: list[str] = []
        for candidate in binding.candidates:
            address = resolve_candidate(process_id, candidate, provider, errors)
            if address is not None:
                addresses.append(address)
        if len(addresses) != len(binding.candidates):
            reason = errors[-1] if errors else "没有找到原来的数据位置"
            raise ValueError(f"这次没有找到原来的数据位置：{reason}")
        resolved_bindings.append(
            ModifierBinding(
                field_key=binding.field_key,
                addresses=tuple(addresses),
                memory_type=binding.memory_type,
                candidates=binding.candidates,
            )
        )
    return tuple(resolved_bindings)


def resolve_candidate(
    process_id: int,
    candidate: LocatorCandidate,
    provider: AddressLocatorProvider,
    errors: list[str] | None = None,
) -> int | None:
    """依次尝试一个候选地址的全部定位器，返回首个成功地址。"""
    local_errors = errors if errors is not None else []
    for locator in candidate.locators:
        try:
            address = provider.resolve(process_id, locator)
            return address
        except (ValueError, RuntimeError, OSError) as error:
            local_errors.append(str(error))
    return None


class MemoryModificationEngine:
    """按修改器绑定把用户输入写入目标游戏进程。"""

    def __init__(
        self,
        runtime: GameRuntimeProbe,
        memory: ProcessMemoryAccess,
        locators: AddressLocatorProvider | None = None,
        audit: WriteAuditLog | None = None,
    ) -> None:
        """注入进程、内存、可选定位器和可选写入审计，初始化后返回空。"""
        self._runtime = runtime
        self._memory = memory
        self._locators = locators
        self._audit = audit

    async def apply(
        self,
        workspace: GameWorkspace,
        modifier: ModifierDefinition,
        values: Mapping[str, ModifierScalar],
        channel: WriteChannel = WriteChannel.LOCAL_UI,
        record_audit: bool = True,
    ) -> ModificationResult:
        """写入全部目标并读回，按需把这次写入记入审计日志。"""
        started = time.perf_counter()
        try:
            result = await self._apply_checked(workspace, modifier, values)
        except Exception as error:
            if record_audit:
                self._record_audit(
                    workspace,
                    modifier,
                    values,
                    channel,
                    started,
                    False,
                    f"{type(error).__name__}: {error}",
                )
            raise
        if record_audit:
            self._record_audit(
                workspace,
                modifier,
                values,
                channel,
                started,
                result.success,
                result.message,
            )
        return result

    def _record_audit(
        self,
        workspace: GameWorkspace,
        modifier: ModifierDefinition,
        values: Mapping[str, ModifierScalar],
        channel: WriteChannel,
        started: float,
        success: bool,
        detail: str,
    ) -> None:
        """把一次写入尝试写入审计日志，未配置审计时返回空。"""
        if self._audit is None:
            return
        address_count = sum(
            len(binding.addresses)
            for binding in modifier.bindings
            if binding.field_key in values
        )
        event = WriteAuditEvent(
            workspace_id=workspace.id,
            modifier_id=modifier.id,
            channel=channel,
            requested_fields=tuple(sorted(values)),
            requested_values=", ".join(
                f"{key}={value}" for key, value in sorted(values.items())
            ),
            address_count=address_count,
            success=success,
            detail=detail,
            duration_ms=int((time.perf_counter() - started) * 1000),
            process_id=modifier.process_id,
        )
        try:
            self._audit.record(event)
        except OSError:
            return

    async def _apply_checked(
        self,
        workspace: GameWorkspace,
        modifier: ModifierDefinition,
        values: Mapping[str, ModifierScalar],
    ) -> ModificationResult:
        """校验身份和地址后写入全部目标并读回，返回修改结果。"""
        status = self._runtime.inspect(workspace)
        if not status.running or status.process_id is None:
            raise ValueError("游戏尚未运行，请先启动游戏并进入一局")
        if not game_fingerprint_matches(status, modifier):
            raise ValueError("游戏已经更新，旧修改器不再适用，请重新制作")
        same_process = runtime_matches_modifier(status, modifier)
        requested_fields = tuple(
            binding.field_key for binding in modifier.bindings if binding.field_key in values
        )
        if not requested_fields:
            return ModificationResult(success=False, message="修改器没有可写入的内存地址")

        if same_process and all(
            binding.addresses for binding in modifier.bindings if binding.field_key in values
        ):
            active_bindings = modifier.bindings
        else:
            if (
                not same_process
                and modifier.persistence_status is not PersistenceStatus.STABLE
            ):
                raise ValueError("游戏已经重启，请先在右侧完成一次重启验证")
            if self._locators is None:
                raise ValueError("这个修改器没有可用的持久化定位规则，请重新制作")
            active_bindings = resolve_bindings(
                status.process_id,
                modifier.bindings,
                self._locators,
                requested_fields,
            )

        total_addresses = 0
        written_addresses = 0
        all_candidates = []
        readable = {
            candidate.address
            for binding in active_bindings
            if binding.field_key in values
            for candidate in self._memory.read(
                status.process_id,
                binding.memory_type,
                binding.addresses,
            )
        }
        write_check = getattr(self._memory, "is_writable_address", None)
        for binding in active_bindings:
            raw_value = values.get(binding.field_key)
            if raw_value is None:
                continue
            if any(address not in readable for address in binding.addresses):
                raise ValueError("定位到的数据当前不可读取，请重新验证")
            if callable(write_check) and any(
                not write_check(status.process_id, address)
                for address in binding.addresses
            ):
                raise ValueError("定位到的数据不可写入，已停止修改以免破坏游戏")
            target_value = parse_memory_value(binding.memory_type, str(raw_value))
            total_addresses += len(binding.addresses)
            written_addresses += self._memory.write(
                status.process_id,
                binding.memory_type,
                binding.addresses,
                target_value,
            )
            read_back = self._memory.read(
                status.process_id,
                binding.memory_type,
                binding.addresses,
            )
            all_candidates.extend(
                candidate
                for candidate in read_back
                if values_close(binding.memory_type, candidate.value, target_value)
            )

        if total_addresses == 0:
            return ModificationResult(success=False, message="修改器没有可写入的内存地址")
        if written_addresses != total_addresses:
            return ModificationResult(
                success=False,
                message="写入没有完全成功，请确认游戏仍在运行，必要时以管理员权限启动",
            )
        if len(all_candidates) != total_addresses:
            return ModificationResult(
                success=False,
                message="写入后没有验证成功，游戏可能已经刷新了这个数值",
            )
        return ModificationResult(success=True, message="修改成功，游戏数值已更新")

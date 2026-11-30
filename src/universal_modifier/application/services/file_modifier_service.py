"""预览、备份并提交存档或配置文件里的字段修改。"""

import difflib
import os
import re
import tempfile
import time
from datetime import datetime
from collections.abc import Mapping
from pathlib import Path

from universal_modifier.domain.models.audit import WriteAuditEvent, WriteChannel
from universal_modifier.domain.models.file_target import (
    ROOT_INSTALL,
    ROOT_LABELS,
    FileFieldBinding,
    FileFormat,
)
from universal_modifier.domain.models.modifier import ModifierScalar, ModifierValueType
from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.domain.ports.audit import WriteAuditLog
from universal_modifier.domain.ports.file_edit import FileChangePreview, FileChangeResult
from universal_modifier.infrastructure.game.files.ini_document import IniDocument
from universal_modifier.infrastructure.game.files.json_document import JsonDocument

MAX_DIFF_LINES = 20


class FileModifierService:
    """把文件型修改统一成“读取 → 预览 → 备份 → 提交 → 复核”的流程。"""

    def __init__(
        self,
        workspace: GameWorkspace,
        backup_directory: Path,
        audit: WriteAuditLog | None = None,
    ) -> None:
        """绑定游戏目录、备份目录和可选写入审计，初始化后返回空。"""
        self._workspace = workspace
        self._backup_directory = backup_directory
        self._audit = audit
        self._save_roots: dict[str, Path] = {}

    def register_save_roots(self, roots: Mapping[str, Path]) -> None:
        """登记勘察阶段发现的存档根目录，写入时只允许这些位置。"""
        self._save_roots = {key: Path(value) for key, value in roots.items()}

    def resolve_path(self, binding: FileFieldBinding) -> Path:
        """把相对路径解析为所属根目录下的真实路径，越界时抛出值错误。"""
        binding.validate()
        root = self._root_directory(binding.root)
        target = (root / binding.relative_path.replace("\\", "/")).resolve()
        if target != root and root not in target.parents:
            raise ValueError("文件路径超出了存档目录，已拒绝访问")
        if not target.is_file():
            raise ValueError(f"没有找到文件：{binding.relative_path}")
        return target

    def _root_directory(self, root_name: str) -> Path:
        """按存档位置类别返回允许写入的根目录，未确认时抛出值错误。"""
        if root_name == ROOT_INSTALL:
            return self._workspace.directory.resolve()
        root = self._save_roots.get(root_name)
        if root is None:
            label = ROOT_LABELS.get(root_name, root_name)
            raise ValueError(
                f"还没有确认{label}里的存档位置，请先运行一次游戏侦察再修改"
            )
        return root.resolve()

    def read_current(self, binding: FileFieldBinding) -> ModifierScalar:
        """读取字段当前值，返回按字段类型转换后的数值。"""
        path = self.resolve_path(binding)
        document, _text = self._load(path, binding)
        return self._normalize(document.read(binding.selector), binding.value_type)

    def preview(
        self,
        binding: FileFieldBinding,
        new_value: ModifierScalar,
        expected_current: ModifierScalar | None = None,
    ) -> FileChangePreview:
        """生成修改预览，不写入任何文件，返回预览内容。"""
        path = self.resolve_path(binding)
        document, original = self._load(path, binding)
        old_value = self._normalize(document.read(binding.selector), binding.value_type)
        if expected_current is not None and not _same_value(
            old_value, expected_current
        ):
            raise ValueError(
                f"文件里的当前值和你说的一致吗？文件里是 {old_value}，你给的是 {expected_current}"
            )
        document.write(binding.selector, new_value)
        updated = document.render()
        return FileChangePreview(
            path=path,
            selector=binding.selector,
            old_value=old_value,
            new_value=new_value,
            diff_text=_build_diff(original, updated),
        )

    def apply(
        self,
        binding: FileFieldBinding,
        new_value: ModifierScalar,
        expected_current: ModifierScalar,
        channel: WriteChannel = WriteChannel.AI_TOOL,
    ) -> FileChangeResult:
        """备份原文件后原子写入新值并复核，返回修改结果。"""
        started = time.perf_counter()
        target_path = self._safe_path_text(binding)
        try:
            result = self._apply_checked(binding, new_value, expected_current)
        except Exception as error:
            self._record_audit(
                binding,
                new_value,
                channel,
                started,
                False,
                f"{type(error).__name__}: {error}",
                target_path,
            )
            raise
        self._record_audit(
            binding,
            new_value,
            channel,
            started,
            result.success,
            result.message,
            target_path,
            str(result.backup_path) if result.backup_path is not None else "",
        )
        return result

    def _safe_path_text(self, binding: FileFieldBinding) -> str:
        """尽力取出目标文件的绝对路径，取不到时返回空文本。"""
        try:
            return str(self.resolve_path(binding))
        except (ValueError, OSError):
            return ""

    def _apply_checked(
        self,
        binding: FileFieldBinding,
        new_value: ModifierScalar,
        expected_current: ModifierScalar,
    ) -> FileChangeResult:
        """核对当前值、备份并写入，返回修改结果。"""
        path = self.resolve_path(binding)
        document, original = self._load(path, binding)
        old_value = self._normalize(document.read(binding.selector), binding.value_type)
        if not _same_value(old_value, expected_current):
            return FileChangeResult(
                success=False,
                message=(
                    f"文件里的当前值已经变化：现在是 {old_value}，"
                    f"和你确认的 {expected_current} 不一致，已停止写入"
                ),
            )
        document.write(binding.selector, new_value)
        updated = document.render()
        backup_path = self._backup(path, original, binding.encoding)
        _atomic_write(path, updated, binding.encoding)

        check, _text = self._load(path, binding)
        if not _same_value(
            self._normalize(check.read(binding.selector), binding.value_type),
            new_value,
        ):
            return FileChangeResult(
                success=False,
                message="写入后复核失败，文件内容没有变成目标值，可以用备份恢复",
                backup_path=backup_path,
            )
        return FileChangeResult(
            success=True,
            message=f"已写入并复核：{old_value} → {new_value}。请回到游戏重新加载该存档或配置",
            backup_path=backup_path,
        )

    def _record_audit(
        self,
        binding: FileFieldBinding,
        new_value: ModifierScalar,
        channel: WriteChannel,
        started: float,
        success: bool,
        detail: str,
        target_path: str = "",
        backup_path: str = "",
    ) -> None:
        """把一次文件写入尝试记入审计日志，未配置审计时返回空。"""
        if self._audit is None:
            return
        field_name = ".".join(binding.selector)
        event = WriteAuditEvent(
            workspace_id=self._workspace.id,
            modifier_id="",
            channel=channel,
            requested_fields=(field_name,),
            requested_values=f"{field_name}={new_value}",
            address_count=0,
            success=success,
            detail=detail,
            duration_ms=int((time.perf_counter() - started) * 1000),
            target_description=f"文件 {binding.relative_path}",
            workspace_name=self._workspace.name,
            target_path=target_path,
            backup_path=backup_path,
        )
        try:
            self._audit.record(event)
        except OSError:
            return

    def _load(self, path: Path, binding: FileFieldBinding):
        """按格式读取并解析文档，返回文档对象和原始文本。"""
        try:
            text = path.read_text(encoding=binding.encoding)
        except UnicodeDecodeError as error:
            raise ValueError(
                f"这个文件不是 {binding.encoding} 编码，可能是存档被加密或编码不同"
            ) from error
        except OSError as error:
            raise ValueError(f"无法读取文件：{error}") from error
        if binding.format is FileFormat.JSON:
            return JsonDocument(text), text
        return IniDocument(text), text

    def _normalize(
        self,
        value: ModifierScalar,
        value_type: ModifierValueType,
    ) -> ModifierScalar:
        """把文档读到的原始值转换为字段类型，非法时抛出值错误。"""
        if value_type is ModifierValueType.INTEGER:
            return _to_int(value)
        if value_type is ModifierValueType.FLOAT:
            return _to_float(value)
        if value_type is ModifierValueType.BOOLEAN:
            return _to_bool(value)
        if not isinstance(value, str):
            raise ValueError("这个字段在文件里不是文本")
        return value

    def _backup(self, path: Path, original: str, encoding: str) -> Path:
        """把原文件复制到备份目录，返回备份文件路径。"""
        safe_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", self._workspace.name)
        target_dir = self._backup_directory / (safe_name or "未命名游戏")
        target_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup_path = target_dir / f"{stamp}_{path.name}"
        counter = 1
        while backup_path.exists():
            backup_path = target_dir / f"{stamp}_{counter}_{path.name}"
            counter += 1
        backup_path.write_text(original, encoding=encoding)
        return backup_path


def _to_int(value: ModifierScalar) -> int:
    """把原始值转换为整数，失败时抛出值错误。"""
    if isinstance(value, bool):
        raise ValueError("这个字段不是整数")
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not value.is_integer():
            raise ValueError("这个字段在文件里不是整数")
        return int(value)
    text = str(value).strip()
    try:
        return int(text, 10)
    except ValueError:
        raise ValueError(f"文件里的值 {text!r} 不是整数") from None


def _to_float(value: ModifierScalar) -> float:
    """把原始值转换为浮点数，失败时抛出值错误。"""
    if isinstance(value, bool):
        raise ValueError("这个字段不是数字")
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    try:
        return float(text)
    except ValueError:
        raise ValueError(f"文件里的值 {text!r} 不是数字") from None


def _to_bool(value: ModifierScalar) -> bool:
    """把原始值转换为布尔值，失败时抛出值错误。"""
    if isinstance(value, bool):
        return value
    text = str(value).strip().casefold()
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"文件里的值 {text!r} 不是布尔值")


def _same_value(left: ModifierScalar, right: ModifierScalar) -> bool:
    """比较两个值是否等价，返回布尔值。"""
    if isinstance(left, float) or isinstance(right, float):
        try:
            return abs(float(left) - float(right)) <= max(1e-6, abs(float(right)) * 1e-5)
        except (TypeError, ValueError):
            return str(left) == str(right)
    return left == right


def _build_diff(original: str, updated: str) -> str:
    """生成变更差异文本，返回截断后的多行字符串。"""
    diff_lines = list(
        difflib.unified_diff(
            original.splitlines(),
            updated.splitlines(),
            fromfile="修改前",
            tofile="修改后",
            lineterm="",
            n=1,
        )
    )
    if len(diff_lines) > MAX_DIFF_LINES:
        diff_lines = diff_lines[:MAX_DIFF_LINES] + ["……差异过长已截断"]
    return "\n".join(diff_lines)


def _atomic_write(path: Path, text: str, encoding: str) -> None:
    """先写临时文件再替换，避免断电导致文件损坏。"""
    handle, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=str(path.parent),
    )
    try:
        with os.fdopen(handle, "w", encoding=encoding, newline="") as file:
            file.write(text)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary_name, path)
    except OSError:
        Path(temporary_name).unlink(missing_ok=True)
        raise

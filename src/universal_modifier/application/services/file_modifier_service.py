"""预览、备份并提交存档或配置文件里的字段修改。"""

import difflib
from hashlib import file_digest
import shutil
from collections.abc import Callable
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
    SAVE_FILE_SUFFIXES,
    SQLITE_SUFFIXES,
    FileFieldBinding,
    FileFormat,
)
from universal_modifier.domain.models.modifier import ModifierScalar, ModifierValueType
from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.domain.models.write_manifest import WriteManifestEntry
from universal_modifier.domain.ports.audit import WriteAuditLog
from universal_modifier.domain.ports.file_edit import FileChangePreview, FileChangeResult
from universal_modifier.infrastructure.game.files.ini_document import IniDocument
from universal_modifier.infrastructure.game.files.json_document import JsonDocument
from universal_modifier.domain.models.sqlite_target import (
    SqliteDatabaseInfo,
    SqliteFieldBinding,
)
from universal_modifier.infrastructure.game.files.sqlite_store import (
    inspect_database,
    read_value,
    update_value,
)

MAX_DIFF_LINES = 20


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def _has_sidecars(path: Path) -> bool:
    return any(Path(str(path) + suffix).exists() for suffix in ("-wal", "-shm", "-journal"))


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
        # 写入审计前统一 Windows 短路径与长路径，恢复时仍严格检查路径归属。
        self._backup_directory = backup_directory.resolve()
        self._audit = audit
        self._save_roots: dict[str, Path] = {}

    def register_save_roots(self, roots: Mapping[str, Path]) -> None:
        """登记勘察阶段发现的存档根目录，写入时只允许这些位置。"""
        self._save_roots = {key: Path(value) for key, value in roots.items()}

    def resolve_target(self, relative_path: str, root: str = ROOT_INSTALL) -> Path:
        """按存档位置类别解析目标路径，未登记或越界时抛出值错误。"""
        root_directory = self._root_directory(root)
        target = (root_directory / relative_path.replace("\\", "/")).resolve()
        if target != root_directory and root_directory not in target.parents:
            raise ValueError("文件路径超出了存档目录，已拒绝访问")
        return target

    def resolve_path(self, binding: FileFieldBinding) -> Path:
        """把相对路径解析为所属根目录下的真实路径，越界时抛出值错误。"""
        binding.validate()
        target = self.resolve_target(binding.relative_path, binding.root)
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
            if any(key.startswith(f"{root_name}:") for key in self._save_roots):
                raise ValueError(f"{label}有多个存档目录，请使用 inspect_game 列出的完整 location")
            raise ValueError(
                f"还没有确认{label}里的存档位置，请先运行一次游戏侦察再修改"
            )
        return root.resolve()

    def read_current(self, binding: FileFieldBinding) -> ModifierScalar:
        """读取字段当前值，返回按字段类型转换后的数值。"""
        path = self.resolve_path(binding)
        document, _text = self._load(path, binding.format, binding.encoding)
        return self._normalize(document.read(binding.selector), binding.value_type)

    def find_numeric_fields(
        self, relative_path: str, file_format: FileFormat, current_value: int | float, root: str,
    ) -> tuple[tuple[str, ModifierValueType], ...]:
        """按玩家观察到的数值查找可交给现有预览流程的字段。"""
        path = self.resolve_target(relative_path, root)
        document, _ = self._load(path, file_format, "utf-8")
        matches: list[tuple[str, ModifierValueType]] = []
        for selector, value in document.numeric_fields():
            if value != current_value or not all(
                part and part == part.strip() and not any(char in part for char in ".|\r\n")
                for part in selector
            ):
                continue
            value_type = ModifierValueType.INTEGER if isinstance(value, int) else ModifierValueType.FLOAT
            matches.append((".".join(selector), value_type))
            if len(matches) >= 20:
                break
        return tuple(matches)

    def preview(
        self,
        binding: FileFieldBinding,
        new_value: ModifierScalar,
        expected_current: ModifierScalar | None = None,
    ) -> FileChangePreview:
        """生成修改预览，不写入任何文件，返回预览内容。"""
        path = self.resolve_path(binding)
        document, original = self._load(path, binding.format, binding.encoding)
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
        document, original = self._load(path, binding.format, binding.encoding)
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
        raw = path.read_bytes()
        if raw.decode(binding.encoding) != original:
            raise ValueError("存档在生成修改期间发生变化，已停止写入")
        backup_path = self._backup(path, raw)
        _atomic_write(path, updated, binding.encoding, raw)

        check, _text = self._load(path, binding.format, binding.encoding)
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

    def inspect_sqlite(
        self,
        relative_path: str,
        root: str = ROOT_INSTALL,
    ) -> SqliteDatabaseInfo:
        """只读探测 SQLite 存档结构，返回探测结果。"""
        path = self.resolve_target(relative_path, root)
        if not path.is_file():
            raise ValueError(f"没有找到数据库文件：{relative_path}")
        return inspect_database(path)

    def read_sqlite_field(self, binding: SqliteFieldBinding) -> ModifierScalar:
        """读取 SQLite 字段当前值，返回按字段类型转换后的数值。"""
        binding.validate()
        path = self.resolve_target(binding.relative_path, binding.root)
        if not path.is_file():
            raise ValueError(f"没有找到数据库文件：{binding.relative_path}")
        raw = read_value(
            path,
            binding.table,
            binding.column,
            binding.key_column,
            binding.key_value,
        )
        return self._normalize(raw, binding.value_type)

    def preview_sqlite_change(
        self,
        binding: SqliteFieldBinding,
        new_value: ModifierScalar,
        expected_current: ModifierScalar | None = None,
    ) -> FileChangePreview:
        """生成 SQLite 修改预览，不写入数据库，返回预览内容。"""
        old_value = self.read_sqlite_field(binding)
        if expected_current is not None and not _same_value(
            old_value, expected_current
        ):
            raise ValueError(
                f"数据库里的当前值和你说的一致吗？数据库里是 {old_value}，你给的是 {expected_current}"
            )
        path = self.resolve_target(binding.relative_path, binding.root)
        key_text = f"{binding.key_column}={binding.key_value}"
        return FileChangePreview(
            path=path,
            selector=(binding.table, binding.column, key_text),
            old_value=old_value,
            new_value=new_value,
            diff_text=(
                f"{binding.table}.{binding.column}（{key_text}）\n"
                f"- {old_value}\n+ {new_value}"
            ),
        )

    def apply_sqlite_change(
        self,
        binding: SqliteFieldBinding,
        new_value: ModifierScalar,
        expected_current: ModifierScalar,
        channel: WriteChannel = WriteChannel.AI_TOOL,
    ) -> FileChangeResult:
        """备份整个数据库后更新字段并读回复核，返回修改结果。"""
        started = time.perf_counter()
        try:
            target_path = str(self.resolve_target(binding.relative_path, binding.root))
        except (ValueError, OSError):
            target_path = ""
        field_name = f"{binding.table}.{binding.column}"
        try:
            result = self._apply_sqlite_checked(binding, new_value, expected_current)
        except Exception as error:
            self._record_write(
                field_name=field_name,
                relative_path=binding.relative_path,
                new_value=new_value,
                channel=channel,
                started=started,
                success=False,
                detail=f"{type(error).__name__}: {error}",
                target_path=target_path,
            )
            raise
        self._record_write(
            field_name=field_name,
            relative_path=binding.relative_path,
            new_value=new_value,
            channel=channel,
            started=started,
            success=result.success,
            detail=result.message,
            target_path=target_path,
            backup_path=(
                str(result.backup_path) if result.backup_path is not None else ""
            ),
        )
        return result

    def _apply_sqlite_checked(
        self,
        binding: SqliteFieldBinding,
        new_value: ModifierScalar,
        expected_current: ModifierScalar,
    ) -> FileChangeResult:
        """核对当前值、备份整库并更新字段，返回修改结果。"""
        binding.validate()
        path = self.resolve_target(binding.relative_path, binding.root)
        if not path.is_file():
            raise ValueError(f"没有找到数据库文件：{binding.relative_path}")
        raw = read_value(
            path, binding.table, binding.column, binding.key_column, binding.key_value,
        )
        old_value = self._normalize(raw, binding.value_type)
        if not _same_value(old_value, expected_current):
            return FileChangeResult(
                success=False,
                message=(
                    f"数据库里的当前值已经变化：现在是 {old_value}，"
                    f"和你确认的 {expected_current} 不一致，已停止写入"
                ),
            )
        backup_path = self._backup_target(path)
        update_value(
            path,
            binding.table,
            binding.column,
            binding.key_column,
            binding.key_value,
            self._coerce_for_write(new_value, binding.value_type),
            expected=raw,
            backup_path=backup_path,
        )
        verified = self._normalize(
            read_value(
                path,
                binding.table,
                binding.column,
                binding.key_column,
                binding.key_value,
            ),
            binding.value_type,
        )
        if not _same_value(verified, new_value):
            return FileChangeResult(
                success=False,
                message="写入后复核失败，数据库内容没有变成目标值，可以用备份恢复",
                backup_path=backup_path,
            )
        return FileChangeResult(
            success=True,
            message=(
                f"已写入并复核：{old_value} → {new_value}。"
                "请回到游戏重新加载存档；如果游戏正在运行，先退出再启动"
            ),
            backup_path=backup_path,
        )

    def _coerce_for_write(
        self,
        value: ModifierScalar,
        value_type: ModifierValueType,
    ) -> int | float | str:
        """把界面值转换为写入数据库的标量，返回标量。"""
        if value_type is ModifierValueType.INTEGER:
            return _to_int(value)
        if value_type is ModifierValueType.FLOAT:
            return _to_float(value)
        if value_type is ModifierValueType.BOOLEAN:
            return 1 if _to_bool(value) else 0
        return str(value)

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
        """把一次文本文件写入记入审计日志，未配置审计时返回空。"""
        self._record_write(
            field_name=".".join(binding.selector),
            relative_path=binding.relative_path,
            new_value=new_value,
            channel=channel,
            started=started,
            success=success,
            detail=detail,
            target_path=target_path,
            backup_path=backup_path,
        )

    def _record_write(
        self,
        *,
        field_name: str,
        relative_path: str,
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
        target_digest = backup_digest = ""
        if success and backup_path and target_path:
            try:
                target = Path(target_path)
                if not (target.suffix.lower() in SQLITE_SUFFIXES and _has_sidecars(target)):
                    target_digest = _digest(target)
                    backup_digest = _digest(Path(backup_path))
            except OSError:
                detail += "。文件摘要读取失败，不能自动恢复"
        event = WriteAuditEvent(
            target_digest=target_digest,
            backup_digest=backup_digest,
            workspace_id=self._workspace.id,
            modifier_id="",
            channel=channel,
            requested_fields=(field_name,),
            requested_values=f"{field_name}={new_value}",
            address_count=0,
            success=success,
            detail=detail,
            duration_ms=int((time.perf_counter() - started) * 1000),
            target_description=f"文件 {relative_path}",
            workspace_name=self._workspace.name,
            target_path=target_path,
            backup_path=backup_path,
        )
        try:
            self._audit.record(event)
        except OSError:
            return

    def restore_backup(self, entry: WriteManifestEntry, ensure_closed: Callable[[], None]) -> Path:
        """只接受当前工作区的完整记录。核对两端摘要，再备份现状并原子替换。"""
        if not entry.can_restore or entry.workspace_id != self._workspace.id:
            raise ValueError("缺少校验记录或游戏不匹配，不能自动恢复")
        target = Path(entry.target_path)
        backup = Path(entry.backup_path)
        roots = (self._workspace.directory, *self._save_roots.values())
        if (not target.is_absolute() or target.resolve() != target
                or not any(root.resolve() in target.parents for root in roots)
                or target.suffix.lower() not in SAVE_FILE_SUFFIXES):
            raise ValueError("原文件不在当前游戏已确认的存档目录内")
        if (not backup.is_absolute() or backup.resolve() != backup
                or self._backup_directory.resolve() not in backup.parents
                or not backup.name.endswith("_" + target.name) or backup == target):
            raise ValueError("备份不属于当前备份目录或文件名不匹配")

        def check_target() -> None:
            ensure_closed()
            if target.suffix.lower() in SQLITE_SUFFIXES and _has_sidecars(target):
                raise ValueError("数据库仍有事务文件，请正常关闭游戏和数据库工具后再试")
            if target.resolve() != target or _digest(target) != entry.target_digest:
                raise ValueError("文件已有新进度或被其他程序改动，已停止恢复")

        started = time.perf_counter()
        check_target()
        if _digest(backup) != entry.backup_digest:
            raise ValueError("备份内容已变化，不能恢复")
        before = self._backup_target(target)
        with target.open("rb") as source, before.open("xb") as copy:
            shutil.copyfileobj(source, copy)
            copy.flush()
            os.fsync(copy.fileno())
        if _digest(before) != entry.target_digest:
            raise ValueError("恢复前备份校验失败，原文件未改动")
        handle, name = tempfile.mkstemp(dir=target.parent, suffix=".tmp")
        staged = Path(name)
        try:
            with os.fdopen(handle, "wb") as dest, backup.open("rb") as source:
                shutil.copyfileobj(source, dest)
                dest.flush()
                os.fsync(dest.fileno())
            if _digest(staged) != entry.backup_digest:
                raise ValueError("恢复副本校验失败，原文件未改动")
            check_target()
            os.replace(staged, target)
        finally:
            staged.unlink(missing_ok=True)
        if _digest(target) != entry.backup_digest:
            raise ValueError(f"恢复后校验失败，已保留此前版本 {before}")
        self._record_write(
            field_name="恢复备份", relative_path=target.name, new_value=backup.name,
            channel=WriteChannel.LOCAL_UI, started=started, success=True,
            detail="已恢复并校验，恢复前版本已另外备份", target_path=str(target), backup_path=str(before),
        )
        return before

    def _load(self, path: Path, file_format: FileFormat, encoding: str):
        """按格式读取并解析文档，返回文档对象和原始文本。"""
        try:
            with path.open(encoding=encoding, newline="") as stream:
                text = stream.read(8 * 1024 * 1024 + 1)
        except UnicodeDecodeError as error:
            raise ValueError(
                f"这个文件不是 {encoding} 编码，可能是存档被加密或编码不同"
            ) from error
        except OSError as error:
            raise ValueError(f"无法读取文件：{error}") from error
        if file_format is FileFormat.JSON:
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

    def _backup(self, path: Path, original: bytes) -> Path:
        """把原文件内容备份到备份目录，返回备份文件路径。"""
        backup_path = self._backup_target(path)
        with backup_path.open("xb") as stream:
            stream.write(original)
            stream.flush()
            os.fsync(stream.fileno())
        if backup_path.read_bytes() != original:
            raise ValueError("备份校验失败，原存档未改动")
        return backup_path

    def _backup_target(self, path: Path) -> Path:
        """生成不重名的备份文件路径，返回路径。"""
        safe_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", self._workspace.name)
        target_dir = self._backup_directory / (safe_name or "未命名游戏")
        target_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        candidate = target_dir / f"{stamp}_{path.name}"
        counter = 1
        while candidate.exists():
            candidate = target_dir / f"{stamp}_{counter}_{path.name}"
            counter += 1
        return candidate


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


def _atomic_write(path: Path, text: str, encoding: str, original: bytes) -> None:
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
        if path.read_bytes() != original:
            raise ValueError("存档已改变，请重新预览")
        os.replace(temporary_name, path)
    finally:
        Path(temporary_name).unlink(missing_ok=True)

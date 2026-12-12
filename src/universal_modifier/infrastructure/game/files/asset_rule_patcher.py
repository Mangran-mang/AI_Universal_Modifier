"""按规则改写资源容器里的文本片段。

这一层只负责「安全地改文件」：备份原件、记录指纹、原子替换、写后复核、随时还原。
具体容器格式由编解码器决定，具体改哪条规则由调用方给出。
"""

import os
import time
from collections.abc import Callable
from hashlib import file_digest
from pathlib import Path

from universal_modifier.domain.models.asset_patch import (
    AssetPatchResult,
    AssetRulePatch,
)
from universal_modifier.domain.ports.asset_codec import ContainerCodec

DEFAULT_STATE_DIR = ".aium-asset"
DIGEST_FILE = "produced.txt"


class AssetRulePatcher:
    """在保持可还原的前提下按规则改写资源容器。"""

    def __init__(
        self,
        codec: ContainerCodec,
        state_dir_name: str = DEFAULT_STATE_DIR,
        ensure_closed: Callable[[], None] | None = None,
    ) -> None:
        """注入编解码器、备份目录名和可选的「游戏已关闭」检查。"""
        self._codec = codec
        self._state_dir_name = state_dir_name
        self._ensure_closed = ensure_closed

    def apply(
        self,
        game: Path,
        patch: AssetRulePatch,
        expected_digest: str = "",
    ) -> AssetPatchResult:
        """把规则应用到容器上，返回修改结果。"""
        patch.validate()
        self._check_closed()
        target = self._resolve(game, patch.container)
        if not target.is_file():
            raise ValueError(f"没有找到资源容器：{patch.container}")
        if not self._codec.supports(target):
            raise ValueError("这个容器格式当前不支持修改")

        state = self._state_directory(target)
        original = state / "original"
        current = self._digest(target)

        if not original.is_file():
            if expected_digest and current != expected_digest:
                raise ValueError(
                    "资源包版本与已验证版本不一致，或已被其他工具改动，已拒绝修改"
                )
            self._write_atomic(original, target.read_bytes())
            if self._digest(original) != current:
                raise ValueError("原始资源备份校验失败，已停止")
        original_digest = self._verified_backup_digest(original)
        if expected_digest and original_digest != expected_digest:
            raise ValueError("原始备份版本与已验证版本不一致，已停止")
        produced = self._produced_digests(state)
        if current != original_digest and current not in produced:
            raise ValueError("资源包已被其他工具改动，已停止，避免覆盖别人的修改")

        text = self._codec.read_text(original, patch.entry)
        occurrences = text.count(patch.original_fragment)
        if occurrences != 1:
            raise ValueError(
                f"原文片段在 {patch.entry} 里命中 {occurrences} 次，"
                "无法确定改的是哪一处，已停止"
            )
        patched_text = text.replace(patch.original_fragment, patch.replacement)

        staged = self._staging_path(target)
        try:
            # 编解码器内部已经做过写后读回复核，这里不再从路径打开临时文件，
            # 否则 Windows 上会留下句柄让 os.replace 失败。
            self._codec.write_text(original, patch.entry, patched_text, staged)
            self._check_closed()
            if self._digest(target) != current:
                raise ValueError("资源包在生成期间发生变化，请重新检查后再试")
            after = self._digest(staged)
            # 先持久化指纹。无法登记时不提交，否则下次无法辨认本工具的产物。
            self._record_produced(state, after)
            self._replace_with_retry(staged, target, current)
        finally:
            self._discard(staged)

        if self._digest(target) != after:
            raise ValueError("写入后资源包校验不一致，请检查游戏更新")
        return AssetPatchResult(
            success=True,
            message="资源已按规则修改并复核通过",
            container_path=str(target),
            backup_path=str(original),
            digest_before=current,
            digest_after=after,
        )

    def restore(self, game: Path, container: str, *, expected_digest: str = "") -> AssetPatchResult:
        """用备份还原容器，返回还原结果。"""
        self._check_closed()
        target = self._resolve(game, container)
        if not target.is_file():
            raise ValueError(f"没有找到资源容器：{container}")
        state = self._state_directory(target)
        original = state / "original"
        if not original.is_file():
            return AssetPatchResult(
                success=False,
                message="没有找到原始备份，无法还原。可用游戏平台自带的文件校验修复",
                container_path=str(target),
            )
        before = self._digest(target)
        original_digest = self._verified_backup_digest(original)
        if expected_digest and original_digest != expected_digest:
            raise ValueError("原始资源备份与已验证版本不符，已停止还原")
        if before != original_digest and before not in self._produced_digests(state):
            raise ValueError("资源包已更新或被其他工具修改，无法安全还原，已保留现有文件")
        staged = self._staging_path(target)
        try:
            staged.write_bytes(original.read_bytes())
            if self._digest(staged) != original_digest:
                raise ValueError("还原副本校验失败，已停止")
            self._check_closed()
            self._replace_with_retry(staged, target, before, restoring=True)
        finally:
            self._discard(staged)
        after = self._digest(target)
        if after != original_digest:
            raise ValueError("还原后文件校验未通过，请检查游戏更新")
        return AssetPatchResult(
            success=True,
            message="已还原为原始资源",
            container_path=str(target),
            backup_path=str(original),
            digest_before=before,
            digest_after=after,
        )

    def is_patched(self, game: Path, container: str) -> bool:
        """判断容器当前是否处于已修改状态，返回布尔值。"""
        target = self._resolve(game, container)
        original = self._state_directory(target) / "original"
        if not target.is_file() or not original.is_file():
            return False
        return self._digest(target) != self._digest(original)

    def _check_closed(self) -> None:
        """要求游戏已关闭，未配置检查时直接返回。"""
        if self._ensure_closed is not None:
            self._ensure_closed()

    def _resolve(self, game: Path, container: str) -> Path:
        """把相对路径解析为游戏目录内的真实路径，越界时抛出值错误。"""
        root = game.resolve()
        target = (root / container.replace("\\", "/")).resolve()
        if target != root and root not in target.parents:
            raise ValueError("资源路径超出了游戏目录，已拒绝访问")
        return target

    def _state_directory(self, target: Path) -> Path:
        """返回该容器的备份目录，不存在时创建。"""
        directory = target.parent / self._state_dir_name / target.name
        directory.mkdir(parents=True, exist_ok=True)
        return directory

    def _staging_path(self, target: Path) -> Path:
        """在同目录内生成一个不重名的临时文件路径，返回路径。"""
        for index in range(100):
            candidate = target.with_name(f"{target.name}.aium-{index}.tmp")
            if not candidate.exists():
                return candidate
        raise ValueError("临时文件名冲突过多，请清理后再试")

    def _replace_with_retry(
        self, staged: Path, target: Path, expected: str, *, restoring: bool = False, attempts: int = 6,
    ) -> None:
        """原子替换目标文件，遇到短暂占用时重试几次。"""
        last_error: OSError | None = None
        for attempt in range(max(1, attempts)):
            if attempt:
                self._check_closed()
            try:
                if self._digest(target) != expected:
                    action = "还原" if restoring else "提交"
                    raise ValueError(f"资源包在{action}期间发生变化，已停止")
                os.replace(staged, target)
                return
            except OSError as error:
                last_error = error
                time.sleep(0.15)
        raise ValueError(
            f"资源文件正被占用，写入失败：{last_error}。请关闭游戏或其他读取该文件的程序后重试"
        )

    @staticmethod
    def _discard(path: Path) -> None:
        """尽力删除临时文件，删不掉时忽略（文件可能仍被句柄占用）。"""
        try:
            path.unlink(missing_ok=True)
        except OSError:
            return

    @staticmethod
    def _digest(path: Path) -> str:
        """计算文件摘要，返回十六进制字符串。"""
        with path.open("rb") as stream:
            return file_digest(stream, "sha256").hexdigest()

    def _verified_backup_digest(self, original: Path) -> str:
        digest = self._digest(original)
        marker = original.with_name("original.digest")
        if marker.exists():
            if marker.read_text(encoding="ascii").strip() != digest:
                raise ValueError("原始资源备份已发生变化，已停止")
        else:
            # 兼容旧版备份，首次读取时登记当前摘要。
            self._write_atomic(marker, digest.encode("ascii"))
        return digest

    def _produced_digests(self, state: Path) -> set[str]:
        """读取本工具生成过的摘要集合，返回集合。

        同时兼容旧版布局：旧版用 ``<摘要>.sha256`` 空文件记录自己生成过的版本，
        不认这种写法会把用户已经改过的资源误判成「被其他工具改动」。
        """
        produced: set[str] = set()
        path = state / DIGEST_FILE
        if path.is_file():
            try:
                text = path.read_text(encoding="utf-8")
            except OSError:
                text = ""
            produced.update(line.strip() for line in text.splitlines() if line.strip())
        try:
            produced.update(item.stem for item in state.glob("*.sha256") if item.stem)
        except OSError:
            pass
        return produced

    def _record_produced(self, state: Path, digest: str) -> None:
        """记录一个新生成的摘要，完成后返回空。"""
        path = state / DIGEST_FILE
        produced = self._produced_digests(state)
        produced.add(digest)
        self._write_atomic(path, ("\n".join(sorted(produced)) + "\n").encode("ascii"))

    @staticmethod
    def _write_atomic(target: Path, contents: bytes) -> None:
        """把内容原子写入目标文件，完成后返回空。"""
        target.parent.mkdir(parents=True, exist_ok=True)
        staged = target.with_name(f"{target.name}.aium-original.tmp")
        try:
            with staged.open("wb") as stream:
                stream.write(contents)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(staged, target)
        finally:
            staged.unlink(missing_ok=True)

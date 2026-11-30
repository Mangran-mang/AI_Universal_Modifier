"""在常见的用户目录里只读查找可能是存档的位置。"""

import re
from collections.abc import Iterator
from pathlib import Path

from universal_modifier.domain.models.game_profile import (
    SaveCandidate,
    SaveLocationKind,
)
from universal_modifier.domain.models.workspace import GameWorkspace

# 只有这些后缀才可能被文本编辑器直接修改；.sav / .dat 通常是二进制，不列入。
EDITABLE_SUFFIXES = frozenset(
    {".json", ".ini", ".cfg", ".conf", ".properties", ".xml", ".txt"}
)
MAX_ENTRIES_PER_DIRECTORY = 1500
MAX_CANDIDATES_PER_KIND = 4
MAX_WALK_DEPTH = 2
MAX_SAMPLE_FILES = 6
MAX_EDITABLE_FILES = 10
MIN_TOKEN_LENGTH = 3
STOP_TOKENS = frozenset({"game", "the", "and", "steam", "common", "exe", "data"})
# 用户目录下这些文件夹几乎不会是游戏存档，直接跳过以免遍历上万个子目录。
NOISY_DIRECTORIES = frozenset(
    {
        "microsoft",
        "packages",
        "programs",
        "temp",
        "cache",
        "caches",
        "google",
        "mozilla",
        "nvidia",
        "intel",
        "amd",
        "d3dscache",
        "connecteddevicesplatform",
        "crashdumps",
        "obs-studio",
        "slack",
        "discord",
        "spotify",
        "zoom",
        "wps",
    }
)
# 单次查找最多列举这么多个目录，避免在巨大的用户目录上卡住。
MAX_DIRECTORIES_VISITED = 1200


class UserDataSaveLocator:
    """按游戏名在 AppData、文档和 Steam 用户数据里查找存档目录。"""

    def find(self, workspace: GameWorkspace) -> tuple[SaveCandidate, ...]:
        """只读查找可能的存档目录，返回按可编辑性排序的候选。"""
        tokens = _name_tokens(workspace)
        found: list[SaveCandidate] = []
        seen: set[Path] = set()

        # Steam 存档靠 appid 定位，不依赖游戏名，所以在名字匹配之外单独查找。
        budget = [MAX_DIRECTORIES_VISITED]
        if tokens:
            for kind, root in _search_roots():
                if budget[0] <= 0:
                    break
                matched = 0
                for directory in _matching_children(
                    root, tokens, MAX_WALK_DEPTH, budget
                ):
                    if directory in seen:
                        continue
                    seen.add(directory)
                    found.append(_describe(kind, directory))
                    matched += 1
                    if matched >= MAX_CANDIDATES_PER_KIND:
                        break

        for directory in _steam_userdata_directories(workspace):
            if directory in seen:
                continue
            seen.add(directory)
            found.append(_describe(SaveLocationKind.STEAM_USERDATA, directory))

        found.sort(key=lambda item: (not item.editable_files, -item.file_count))
        return tuple(found)


def _name_tokens(workspace: GameWorkspace) -> tuple[str, ...]:
    """从游戏名和目录名提取用于匹配的片段，返回小写片段元组。"""
    sources = [workspace.name, workspace.directory.name]
    if workspace.executable_path is not None:
        sources.append(workspace.executable_path.stem)
    tokens: set[str] = set()
    for source in sources:
        for part in re.split(r"[^0-9a-zA-Z\u4e00-\u9fff]+", source.casefold()):
            if len(part) >= MIN_TOKEN_LENGTH and part not in STOP_TOKENS:
                tokens.add(part)
    return tuple(sorted(tokens))


def _search_roots() -> tuple[tuple[SaveLocationKind, Path], ...]:
    """返回要搜索的用户目录，返回类别和路径二元组。"""
    home = Path.home()
    candidates = (
        (SaveLocationKind.LOCAL_LOW, home / "AppData" / "LocalLow"),
        (SaveLocationKind.ROAMING, home / "AppData" / "Roaming"),
        (SaveLocationKind.LOCAL, home / "AppData" / "Local"),
        (SaveLocationKind.DOCUMENTS, home / "Documents"),
        (SaveLocationKind.DOCUMENTS, home / "Documents" / "My Games"),
    )
    return tuple((kind, path) for kind, path in candidates if path.is_dir())


def _matching_children(
    root: Path,
    tokens: tuple[str, ...],
    depth: int,
    budget: list[int],
) -> Iterator[Path]:
    """在限定深度和共享预算内查找名字匹配的目录，逐个产出路径。"""
    queue: list[tuple[Path, int]] = [(root, 0)]
    while queue and budget[0] > 0:
        current, level = queue.pop(0)
        if level >= depth:
            continue
        try:
            entries = sorted(current.iterdir())
        except OSError:
            continue
        for entry in entries:
            budget[0] -= 1
            if budget[0] <= 0:
                return
            try:
                if not entry.is_dir():
                    continue
            except OSError:
                continue
            name = entry.name.casefold()
            if name in NOISY_DIRECTORIES:
                continue
            if any(token in name for token in tokens):
                yield entry
                continue
            queue.append((entry, level + 1))


def _steam_userdata_directories(workspace: GameWorkspace) -> tuple[Path, ...]:
    """按 steam_appid.txt 定位 Steam 云存档目录，返回路径元组。"""
    appid_file = workspace.directory / "steam_appid.txt"
    if not appid_file.is_file():
        return ()
    try:
        appid = appid_file.read_text(encoding="utf-8", errors="ignore").strip()
    except OSError:
        return ()
    if not appid.isdigit():
        return ()
    steamapps = workspace.directory.parent.parent
    userdata = steamapps.parent / "userdata"
    if not userdata.is_dir():
        return ()
    return tuple(sorted(path for path in userdata.glob(f"*/{appid}") if path.is_dir()))


def _describe(kind: SaveLocationKind, directory: Path) -> SaveCandidate:
    """统计目录内的文件和可编辑文件，返回存档候选描述。"""
    editable: list[str] = []
    samples: list[str] = []
    total = 0
    for file_path in _walk_files(directory, MAX_WALK_DEPTH):
        total += 1
        try:
            relative = file_path.relative_to(directory).as_posix()
        except ValueError:
            relative = file_path.name
        if len(samples) < MAX_SAMPLE_FILES:
            samples.append(relative)
        if (
            file_path.suffix.casefold() in EDITABLE_SUFFIXES
            and len(editable) < MAX_EDITABLE_FILES
        ):
            editable.append(relative)
        if total >= MAX_ENTRIES_PER_DIRECTORY:
            break
    return SaveCandidate(
        kind=kind,
        path=directory,
        file_count=total,
        editable_files=tuple(editable),
        sample_files=tuple(samples),
    )


def _walk_files(directory: Path, depth: int) -> Iterator[Path]:
    """在限定深度内遍历文件，逐个产出路径。"""
    if depth < 0:
        return
    try:
        entries = sorted(directory.iterdir())
    except OSError:
        return
    for entry in entries:
        try:
            if entry.is_dir():
                if depth > 0:
                    yield from _walk_files(entry, depth - 1)
                continue
            if entry.is_file():
                yield entry
        except OSError:
            continue

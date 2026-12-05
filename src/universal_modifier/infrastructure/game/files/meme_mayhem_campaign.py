"""调整已核对版本的普通战役开局基础金币。"""

from hashlib import file_digest
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import psutil


BUNDLE = Path("Meme Mayhem_Data/StreamingAssets/aa/StandaloneWindows64/defaultlocalgroup_assets_all.bundle")
ORIGINAL_SHA256 = "d2c5f36b90596429e78d6b2debf612b4b71f7f44b2157ea26068d0f33cfb1050"
ASSET = "Assets/Bundles/Levels/Main/Assets/Scripts/MetaSystems/Campaign/DataHelpers/CampaignDataHelper.lua.txt"
ORIGINAL_RULE = "return campaign_data.start_gold or 0"


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def _check_closed(game: Path) -> None:
    executable = game / "Meme Mayhem.exe"
    for process in psutil.process_iter(["name", "exe"]):
        if (process.info["name"] or "").casefold() == executable.name.casefold():
            if not process.info["exe"] or Path(process.info["exe"]) == executable:
                raise ValueError("请先保存并退出游戏，再应用普通对局金币设置。")


def _campaign_bundle(original: bytes, amount: int) -> bytes:
    import UnityPy

    env = UnityPy.load(original)
    asset = env.container[ASSET].read()
    if asset.m_Script.count(ORIGINAL_RULE) != 1:
        raise ValueError("开局金币规则与已验证版本不同。")
    expected = asset.m_Script.replace(ORIGINAL_RULE, f"return {amount}")
    asset.m_Script = expected
    asset.save()
    packed = env.file.save(packer="lz4")
    if UnityPy.load(packed).container[ASSET].read().m_Script != expected:
        raise ValueError("新资源包的金币规则未通过读回复核。")
    return packed


def _stage(contents: bytes, directory: Path) -> Path:
    with NamedTemporaryFile(dir=directory, delete=False) as stream:
        path = Path(stream.name)
    try:
        with path.open("wb") as output:
            output.write(contents)
            output.flush()
            os.fsync(output.fileno())
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path


def set_campaign_gold(game: Path, amount: int | None) -> None:
    """用原始包生成可还原的资源，None 表示还原原版。"""
    if amount is not None and (type(amount) is not int or not 0 <= amount <= 999_999):
        raise ValueError("请输入 0 至 999999 的整数")
    game = game.resolve()
    _check_closed(game)
    target = game / BUNDLE
    current = _digest(target)
    backups = target.parent / ".aium-campaign"
    original = backups / "original.bundle"
    if current != ORIGINAL_SHA256 and not (backups / (current + ".sha256")).is_file():
        raise ValueError("资源包版本未知或已被其他工具改动，请检查游戏版本。")
    if amount is None and current == ORIGINAL_SHA256:
        return
    backups.mkdir(exist_ok=True)
    if not original.exists() and current == ORIGINAL_SHA256:
        copy = _stage(target.read_bytes(), backups)
        try:
            if _digest(copy) != ORIGINAL_SHA256:
                raise ValueError("原始资源备份校验失败。")
            os.replace(copy, original)
        finally:
            copy.unlink(missing_ok=True)
    if not original.is_file() or _digest(original) != ORIGINAL_SHA256:
        raise ValueError("原始资源备份缺失或校验失败。")
    contents = original.read_bytes()
    if amount is not None:
        contents = _campaign_bundle(contents, amount)
    pending = _stage(contents, target.parent)
    try:
        _check_closed(game)
        if _digest(target) != current:
            raise ValueError("资源包在生成期间发生变化，请重新检查。")
        if amount is not None:
            (backups / (_digest(pending) + ".sha256")).touch()
        os.replace(pending, target)
    finally:
        pending.unlink(missing_ok=True)

"""调整已核对版本的普通战役开局基础金币。

这里只描述「哪条规则要改」，具体的安全改写由 AssetRulePatcher 负责，
新增游戏时照这个形状再加一份规则即可，不需要重写备份和校验逻辑。
"""

import shutil
from pathlib import Path

import psutil

from universal_modifier.domain.models.asset_patch import AssetRulePatch
from universal_modifier.infrastructure.game.analysis.unitypy_codec import UnityPyCodec
from universal_modifier.infrastructure.game.files.asset_rule_patcher import (
    AssetRulePatcher,
)

BUNDLE = Path(
    "Meme Mayhem_Data/StreamingAssets/aa/StandaloneWindows64/"
    "defaultlocalgroup_assets_all.bundle"
)
ORIGINAL_SHA256 = "d2c5f36b90596429e78d6b2debf612b4b71f7f44b2157ea26068d0f33cfb1050"
ASSET = (
    "Assets/Bundles/Levels/Main/Assets/Scripts/MetaSystems/Campaign/"
    "DataHelpers/CampaignDataHelper.lua.txt"
)
ORIGINAL_RULE = "return campaign_data.start_gold or 0"
STATE_DIR_NAME = ".aium-campaign"
MAX_GOLD = 999_999


def require_campaign_closed(game: Path) -> None:
    """要求游戏已经退出，运行中抛出值错误。"""
    executable = game / "Meme Mayhem.exe"
    for process in psutil.process_iter(["name", "exe"]):
        if (process.info["name"] or "").casefold() == executable.name.casefold():
            if not process.info["exe"] or Path(process.info["exe"]) == executable:
                raise ValueError("请先保存并退出游戏，再修改游戏文件。")


def _patcher(game: Path) -> AssetRulePatcher:
    """构造绑定当前游戏的补丁器，返回实例。"""
    return AssetRulePatcher(
        UnityPyCodec(),
        state_dir_name=STATE_DIR_NAME,
        ensure_closed=lambda: require_campaign_closed(game),
    )


def _migrate_legacy_backup(game: Path) -> None:
    """把旧版备份目录迁移到新布局，避免老用户还原失败。

    旧版把 ``original.bundle`` 和 ``<摘要>.sha256`` 标记直接放在
    ``.aium-campaign`` 下，新版按容器名分子目录，两种都要搬过去，
    否则已经改过的资源会被误判成「被其他工具改动」。
    """
    target = game / BUNDLE
    legacy_dir = target.parent / STATE_DIR_NAME
    state = legacy_dir / target.name
    legacy = legacy_dir / "original.bundle"
    current = state / "original"
    if legacy.is_file() and not current.is_file():
        state.mkdir(parents=True, exist_ok=True)
        shutil.copy2(legacy, current)
    if legacy_dir.is_dir():
        for marker in legacy_dir.glob("*.sha256"):
            if not marker.is_file():
                continue
            state.mkdir(parents=True, exist_ok=True)
            shutil.copy2(marker, state / marker.name)


def set_campaign_gold(game: Path, amount: int | None) -> None:
    """设置开局基础金币，None 表示还原原版。"""
    if amount is not None and (
        type(amount) is not int or not 0 <= amount <= MAX_GOLD
    ):
        raise ValueError("请输入 0 至 999999 的整数")
    resolved = game.resolve()
    require_campaign_closed(resolved)
    _migrate_legacy_backup(resolved)
    patcher = _patcher(resolved)
    container = BUNDLE.as_posix()

    if amount is None:
        result = patcher.restore(resolved, container, expected_digest=ORIGINAL_SHA256)
        if not result.success:
            raise ValueError(result.message)
        return

    patcher.apply(
        resolved,
        AssetRulePatch(
            container=container,
            entry=ASSET,
            original_fragment=ORIGINAL_RULE,
            replacement=f"return {amount}",
        ),
        expected_digest=ORIGINAL_SHA256,
    )

"""生成《超级键盘侠》官方加载器可读取的本地金币模组。"""

import json
import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

DEFAULT_GOLD = 10_000
MAX_GOLD = 999_999
MOD_FOLDER = "AI Universal Modifier - Gold"
_OWNER = "ai-universal-modifier.meme-mayhem-gold"
_GAME_NAME = "Meme Mayhem"
_STUDIO = "Cr3 Studio"
_SCRIPT_PATH = Path("additions/scripts/Trigger.lua.txt")
_MAX_SAVE_BYTES = 8 * 1024 * 1024

# https://github.com/MemeMayhem/ModExamples/wiki/Api-List#utility
_LUA = '''MOD_MANAGER:AddMod(function(Api)
    local gold_target = @GOLD_TARGET@
    local relic_id = "aium_gold_reserve"
    Api:RegisterRelic(relic_id, {
        id = relic_id,
        display_name = "金币储备",
        description = "加载时将局内金币补足至 " .. gold_target .. "。",
        icon = DCEI.Texture("smh_cookie"),
        rarity = "permanent",
        max_level = 1,
    }, function()
        Api:RunTimer(function()
            local before = Api:GetGold()
            if type(before) == "number" and before < gold_target then
                Api:AddGold(gold_target - before)
                Api:Log("AIUM_GOLD applied " .. before .. " -> " .. tostring(Api:GetGold()))
            end
        end, 0.25, false)
    end, false)

    Api:CopyCharacter("naysayer", {
        id = "aium_gold_character",
        display_name = "金币训练",
        short_description = "使用金币储备的独立模组角色。",
        relics = {relic_id},
    })
end)
'''


def user_data_directory() -> Path:
    return Path.home() / "AppData" / "LocalLow" / _STUDIO / _GAME_NAME


def read_save_fingerprints(directory: Path) -> dict[str, str]:
    """只读比较普通存档和 SQLite 中的存档块，不保留存档内容。"""
    fingerprints = {}
    save = directory / "save.dat"
    if save.is_file():
        with save.open("rb") as stream:
            content = stream.read(_MAX_SAVE_BYTES + 1)
        if len(content) > _MAX_SAVE_BYTES:
            raise ValueError("save.dat 超过本次对照的大小上限")
        fingerprints["save.dat"] = sha256(content).hexdigest()
    database = directory / "database.dat"
    if database.is_file():
        uri = database.resolve().as_uri() + "?mode=ro"
        try:
            with closing(sqlite3.connect(uri, uri=True, timeout=0.2)) as connection:
                row = connection.execute(
                    "SELECT length(Data), substr(Data, 1, ?) FROM FileData WHERE Name = ?",
                    (_MAX_SAVE_BYTES, "save.dat"),
                ).fetchone()
        except sqlite3.Error as error:
            raise ValueError(f"暂时无法读取 database.dat：{error}") from error
        if row is not None:
            size, blob = row
            if not isinstance(blob, bytes) or size > _MAX_SAVE_BYTES:
                raise ValueError("database.dat 的存档块格式或大小不适合对照")
            fingerprints["database.dat 中的 save.dat"] = sha256(blob).hexdigest()
    if not fingerprints:
        raise ValueError("还没找到本地存档，请在普通对局中完成一次保存再记录")
    return fingerprints


def supports_gold_mod(game_directory: Path) -> bool:
    """使用安装目录里的主程序和 Unity 应用身份识别游戏。"""
    if not (game_directory / f"{_GAME_NAME}.exe").is_file():
        return False
    app_info = game_directory / f"{_GAME_NAME}_Data" / "app.info"
    try:
        return app_info.read_text(encoding="utf-8-sig").splitlines() == [_STUDIO, _GAME_NAME]
    except (OSError, UnicodeError):
        return False


def install_gold_mod(game_directory: Path, gold: int, *, mods_directory: Path | None = None) -> Path:
    """生成新模组或更新已有的本项目模组，返回模组目录。"""
    if not supports_gold_mod(game_directory):
        raise ValueError("当前游戏目录无法识别为《超级键盘侠》。")
    if type(gold) is not int or not 1 <= gold <= MAX_GOLD:
        raise ValueError(f"请输入 1 到 {MAX_GOLD} 之间的整数。")
    if mods_directory is None:
        mods_directory = user_data_directory() / "Mods"
    mods_directory.mkdir(parents=True, exist_ok=True)
    destination = mods_directory / MOD_FOLDER
    manifest_path = destination / "manifest.json"
    script = _LUA.replace("@GOLD_TARGET@", str(gold))

    if destination.exists():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            manifest = None
        if not isinstance(manifest, dict) or manifest.get("aium_owner") != _OWNER:
            raise ValueError("模组目录已有同名内容，无法更新。")
        script_path = destination / _SCRIPT_PATH
        if not script_path.resolve().is_relative_to(mods_directory.resolve() / MOD_FOLDER):
            raise ValueError("模组脚本路径已被重定向，无法更新。")
        script_path.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=mods_directory.parent) as temporary:
            pending = Path(temporary) / script_path.name
            pending.write_text(script, encoding="utf-8")
            pending.replace(script_path)
        return destination

    # 在临时目录备齐文件之后再交给游戏加载器，避免读取半成品。
    with TemporaryDirectory(dir=mods_directory.parent) as temporary:
        staging = Path(temporary) / MOD_FOLDER
        script_path = staging / _SCRIPT_PATH
        script_path.parent.mkdir(parents=True)
        script_path.write_text(script, encoding="utf-8")
        manifest = {
            "name": "AI 万能修改器 · 局内金币",
            "description": "在「玩 MOD」模式选择「金币训练」，补充单人对局金币。",
            "aium_owner": _OWNER,
        }
        (staging / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        staging.rename(destination)
    return destination

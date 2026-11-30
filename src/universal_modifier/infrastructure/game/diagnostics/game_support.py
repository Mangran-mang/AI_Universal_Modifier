"""通过安装目录特征判断游戏是否属于本工具的支持范围。

只做只读的文件名和少量文本匹配，不执行任何游戏代码。
"""

from pathlib import Path

from universal_modifier.domain.models.game_support import (
    GameSupportReport,
    SupportVerdict,
)

MAX_SCAN_ENTRIES = 6000
MAX_PROBE_BYTES = 256 * 1024

# 出现这些模块说明游戏有内核级反作弊，任何内存写入都可能触发封禁。
ANTICHEAT_MARKERS = (
    "easyanticheat",
    "battleye",
    "beclient",
    "nprotect",
    "gameguard",
    "xigncode",
    "vanguard",
    "anticheatsdk",
)

# 出现这些文件说明游戏接了推送、云存档或第三方后端，数值通常在服务器端。
# 注意：UnityServicesProjectConfiguration.json 只代表装了基础云服务包，
# 单机游戏也常带，所以单独判断里面的包名，不直接当成联网证据。
ONLINE_FILE_MARKERS = (
    "google-services-desktop.json",
    "google-services.json",
    "playfabparty",
    "firebase",
)

# Unity 云服务配置里出现这些包名，说明有内购或云端经济系统。
ONLINE_PACKAGE_MARKERS = (
    "com.unity.purchasing",
    "com.unity.services.economy",
    "com.unity.services.cloudsave",
    "com.unity.services.playeraccounts",
)

SKIPPED_DIRECTORIES = frozenset({".git", "__pycache__", "node_modules"})


class DirectoryGameSupportInspector:
    """按安装目录特征判断游戏支持范围的实现。"""

    def inspect(self, directory: Path) -> GameSupportReport:
        """扫描安装目录并返回可行性结论。"""
        return inspect_game_directory(directory)


def inspect_game_directory(directory: Path) -> GameSupportReport:
    """扫描安装目录判断支持范围，返回可行性结论。"""
    anticheat: list[str] = []
    online: list[str] = []
    scanned = 0
    stack = [directory]
    while stack and scanned < MAX_SCAN_ENTRIES:
        current = stack.pop()
        try:
            entries = list(current.iterdir())
        except OSError:
            continue
        for entry in entries:
            scanned += 1
            if scanned >= MAX_SCAN_ENTRIES:
                break
            try:
                if entry.is_dir():
                    if entry.name.casefold() not in SKIPPED_DIRECTORIES:
                        stack.append(entry)
                    continue
            except OSError:
                continue
            name = entry.name.casefold()
            if any(marker in name for marker in ANTICHEAT_MARKERS):
                anticheat.append(entry.name)
                continue
            if any(marker in name for marker in ONLINE_FILE_MARKERS):
                online.append(entry.name)
                continue
            if name == "unityservicesprojectconfiguration.json":
                if _mentions_online_packages(entry):
                    online.append(f"{entry.name}（含内购或云端服务）")

    if anticheat:
        return GameSupportReport(
            verdict=SupportVerdict.REFUSED,
            reasons=(
                "安装目录里存在反作弊模块，本工具不提供绕过，也不会对其进程写入",
                "请勿在联机或竞技环境中尝试修改，可能触发封禁",
            ),
            markers=tuple(sorted(set(anticheat))),
        )
    if online:
        return GameSupportReport(
            verdict=SupportVerdict.ONLINE_SUSPECTED,
            reasons=(
                "游戏接入了内购或云服务，货币和进度大概率由服务器保管",
                "即使改动本机显示值，也会在下次同步时被服务器覆盖",
                "本工具只修改本地单机数据；如果这个数值确实是纯本地的，可以继续尝试",
            ),
            markers=tuple(sorted(set(online))),
        )
    return GameSupportReport(
        verdict=SupportVerdict.OFFLINE_LIKELY,
        markers=(),
    )


def _mentions_online_packages(path: Path) -> bool:
    """检查 Unity 云服务配置里是否包含内购或云端包，返回布尔值。"""
    try:
        with path.open("rb") as file:
            data = file.read(MAX_PROBE_BYTES)
    except OSError:
        return False
    text = data.decode("utf-8", errors="ignore").casefold()
    return any(marker in text for marker in ONLINE_PACKAGE_MARKERS)

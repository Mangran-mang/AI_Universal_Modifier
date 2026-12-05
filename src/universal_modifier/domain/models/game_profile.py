"""游戏画像与修改路线计划。"""

from dataclasses import dataclass
from enum import StrEnum
from hashlib import sha256
from pathlib import Path

from universal_modifier.domain.models.game_support import GameSupportReport


class SaveLocationKind(StrEnum):
    """列出可能存放游戏存档或配置的位置类别。"""

    INSTALL_DIRECTORY = "install_directory"
    LOCAL_LOW = "local_low"
    ROAMING = "roaming"
    LOCAL = "local"
    DOCUMENTS = "documents"
    STEAM_USERDATA = "steam_userdata"


SAVE_LOCATION_LABELS: dict[SaveLocationKind, str] = {
    SaveLocationKind.INSTALL_DIRECTORY: "安装目录",
    SaveLocationKind.LOCAL_LOW: "AppData\\LocalLow",
    SaveLocationKind.ROAMING: "AppData\\Roaming",
    SaveLocationKind.LOCAL: "AppData\\Local",
    SaveLocationKind.DOCUMENTS: "我的文档",
    SaveLocationKind.STEAM_USERDATA: "Steam 用户数据",
}


@dataclass(frozen=True, slots=True)
class SaveCandidate:
    """描述一个可能是存档目录的位置和其中的可编辑文件。"""

    kind: SaveLocationKind
    path: Path
    file_count: int
    editable_files: tuple[str, ...] = ()
    sample_files: tuple[str, ...] = ()

    @property
    def location(self) -> str:
        """为同类别下的不同存档目录生成可复用的位置标识。"""
        if self.kind is SaveLocationKind.INSTALL_DIRECTORY:
            return "install"
        identifier = sha256(str(self.path).encode("utf-8")).hexdigest()[:16]
        return f"{self.kind.value}:{identifier}"

    @property
    def label(self) -> str:
        """返回位置类别的中文说明。"""
        return SAVE_LOCATION_LABELS[self.kind]


@dataclass(frozen=True, slots=True)
class GameProfile:
    """汇总一次游戏侦察得到的引擎、支持范围、存档和配置文件信息。"""

    name: str
    engine: str
    executable_name: str
    executable_sha256: str
    support: GameSupportReport
    save_candidates: tuple[SaveCandidate, ...] = ()
    install_config_files: tuple[str, ...] = ()
    adapter_available: bool = False
    notes: tuple[str, ...] = ()


class ModificationRoute(StrEnum):
    """列出可以为当前游戏选择的修改路线。"""

    SAVE_FILE = "save_file"
    SEMANTIC_ADAPTER = "semantic_adapter"
    MEMORY_SCAN = "memory_scan"
    REFUSED = "refused"


ROUTE_LABELS: dict[ModificationRoute, str] = {
    ModificationRoute.SAVE_FILE: "存档或配置文件",
    ModificationRoute.SEMANTIC_ADAPTER: "游戏语义适配器",
    ModificationRoute.MEMORY_SCAN: "通用内存扫描",
    ModificationRoute.REFUSED: "不支持修改",
}


@dataclass(frozen=True, slots=True)
class RoutePlan:
    """保存推荐路线、理由、步骤和风险提示。"""

    route: ModificationRoute
    confidence: str
    reasons: tuple[str, ...]
    steps: tuple[str, ...]
    warnings: tuple[str, ...] = ()

    @property
    def label(self) -> str:
        """返回路线名称的中文说明。"""
        return ROUTE_LABELS[self.route]

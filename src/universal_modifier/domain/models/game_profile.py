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
    # 资源包里的可读脚本或数据文件（Unity 的 .bundle、UE 的 .pak 等）。
    asset_bundles: tuple[str, ...] = ()
    # 游戏是否自带官方模组加载器，可供本地模组扩展。
    mod_support: bool = False
    # 本机可用的外部逆向分析工具名称，例如 il2cpp_dumper。
    external_tools: tuple[str, ...] = ()


class ModificationRoute(StrEnum):
    """列出可以为当前游戏选择的修改路线。"""

    SAVE_FILE = "save_file"
    SEMANTIC_ADAPTER = "semantic_adapter"
    MEMORY_SCAN = "memory_scan"
    ASSET_SCRIPT = "asset_script"
    GAME_MOD = "game_mod"
    EXTERNAL_ANALYSIS = "external_analysis"
    REFUSED = "refused"


ROUTE_LABELS: dict[ModificationRoute, str] = {
    ModificationRoute.SAVE_FILE: "存档或配置文件",
    ModificationRoute.SEMANTIC_ADAPTER: "游戏语义适配器",
    ModificationRoute.MEMORY_SCAN: "通用内存扫描",
    ModificationRoute.ASSET_SCRIPT: "游戏资源包里的脚本或数据",
    ModificationRoute.GAME_MOD: "游戏官方模组接口",
    ModificationRoute.EXTERNAL_ANALYSIS: "外部逆向工具分析后改造",
    ModificationRoute.REFUSED: "不支持修改",
}


@dataclass(frozen=True, slots=True)
class RouteOption:
    """描述一条可选的修改路线，只提供信息，不替模型做决定。"""

    route: ModificationRoute
    available: bool
    confidence: str
    requires: tuple[str, ...] = ()
    reasons: tuple[str, ...] = ()
    steps: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()

    @property
    def label(self) -> str:
        """返回路线名称的中文说明。"""
        return ROUTE_LABELS[self.route]


@dataclass(frozen=True, slots=True)
class RouteCatalogue:
    """列出当前游戏的全部可选路线和已知事实。

    这里刻意不做排序和强制推荐：先给模型一份完整清单和事实，
    由它结合玩家目标判断先走哪条，必要时还可以组合。
    """

    options: tuple[RouteOption, ...] = ()
    facts: tuple[str, ...] = ()

    @property
    def usable(self) -> tuple[RouteOption, ...]:
        """返回当前条件下可直接尝试的路线，数据元组。"""
        return tuple(item for item in self.options if item.available)

    @property
    def suggested(self) -> RouteOption | None:
        """返回把握最高的一条可用路线，没有时返回空值。"""
        ordered = sorted(
            self.usable,
            key=lambda item: CONFIDENCE_RANK.get(item.confidence, 0),
            reverse=True,
        )
        return ordered[0] if ordered else None


CONFIDENCE_RANK: dict[str, int] = {"高": 3, "中": 2, "低": 1}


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

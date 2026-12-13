"""供 AI 工具调用的游戏扫描、修改器生成和应用服务。"""

from dataclasses import dataclass, field, replace
from collections import Counter
from hashlib import file_digest
import math
import re
from pathlib import Path
from threading import Lock
from typing import Mapping

from universal_modifier.application.services.modification_mode import persistent_required
from universal_modifier.application.services.write_confirmation import WritePreview, require_confirmation
from universal_modifier.application.services.file_modifier_service import (
    FileModifierService,
)
import json

from universal_modifier.application.services.analysis_service import AnalysisService
from universal_modifier.domain.models.asset_patch import AssetPatchResult, AssetRulePatch
from universal_modifier.domain.models.game_mod import GameModPackage
from universal_modifier.infrastructure.game.analysis.unitypy_codec import UnityPyCodec
from universal_modifier.infrastructure.game.files.asset_rule_patcher import AssetRulePatcher
from universal_modifier.infrastructure.game.mods.mod_installer import ModInstaller
from universal_modifier.application.services.route_planner import (
    plan_route,
    route_catalogue,
)
from universal_modifier.application.services.web_search_service import WebSearchService
from universal_modifier.infrastructure.game.analysis.external_tools import (
    detect_available,
    detect_mod_support,
    scan_asset_containers,
)
from universal_modifier.domain.models.common import new_id
from universal_modifier.domain.models.audit import WriteChannel
from universal_modifier.domain.models.experience import ExperienceRecord, MethodKind, MethodScope
from universal_modifier.domain.models.failure_memory import FailureCause, FailureRecord
from universal_modifier.domain.models.file_target import (
    ROOT_INSTALL,
    FileFieldBinding,
    FileFormat,
)
from universal_modifier.domain.models.game_identity import GameIdentity
from universal_modifier.domain.models.game_profile import (
    GameProfile,
    RouteCatalogue,
    RoutePlan,
)
from universal_modifier.domain.models.game_support import (
    GameSupportReport,
    SupportVerdict,
)
from universal_modifier.domain.models.locator import (
    LocatorCandidate,
    ModuleOffsetLocator,
)
from universal_modifier.domain.models.memory_scan import (
    MAX_REFINEMENT_CANDIDATES,
    MemoryValueType,
    ScanCandidate,
    ScanSession,
    parse_memory_value,
)
from universal_modifier.domain.models.modifier import (
    EffectStatus,
    ModifierBinding,
    ModifierDefinition,
    ModifierField,
    ModifierScalar,
    ModifierValueType,
    PersistenceStatus,
)
from universal_modifier.domain.models.tool_outcome import ToolError, ToolStatus
from universal_modifier.domain.models.user_preference import UserPreference
from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.domain.models.write_manifest import WriteManifestEntry
from universal_modifier.domain.ports.experience import ExperienceRepository
from universal_modifier.domain.ports.failure import FailureMemoryRepository
from universal_modifier.domain.ports.file_edit import FileChangePreview, FileChangeResult
from universal_modifier.domain.ports.game_identity import GameIdentityProvider
from universal_modifier.domain.ports.game_support import GameSupportInspector
from universal_modifier.domain.models.sqlite_target import (
    SqliteDatabaseInfo,
    SqliteFieldBinding,
)
from universal_modifier.domain.ports.save_locator import SaveLocator
from universal_modifier.domain.ports.locator import AddressLocatorProvider
from universal_modifier.domain.ports.memory_access import (
    GameRuntimeProbe,
    GameRuntimeStatus,
    ProcessMemoryAccess,
    ScanSessionRepository,
)
from universal_modifier.domain.ports.modifier import (
    ModificationEngine,
    ModificationResult,
    ModifierRepository,
    ModifierValidationResult,
)
from universal_modifier.domain.ports.user_preference import UserPreferenceStore

MAX_BINDING_ADDRESSES = 1
MAX_SCAN_RESULTS = 200000
DEFAULT_SCAN_RESULTS = MAX_SCAN_RESULTS
MAX_POINTER_SCAN_ADDRESSES = 3
# 本工具安装的模组统一用这个归属标识，卸载时靠它确认不是别人的内容。
MOD_OWNER = "ai-universal-modifier.game-mod"
# 同一条路线连续失败到这次数，就不再接受同类调用，强制模型换路。
MAX_ROUTE_FAILURES = 5
ROUTE_MEMORY = "memory"
ROUTE_ASSET = "asset"
CONFIG_SUFFIXES = frozenset(
    {".json", ".ini", ".cfg", ".conf", ".properties", ".xml", ".db", ".sqlite", ".sqlite3"}
)
MAX_CONFIG_SCAN_ENTRIES = 4000
MAX_CONFIG_FILE_BYTES = 8 * 1024 * 1024
SKIPPED_DIRECTORIES = frozenset(
    {".git", "__pycache__", "node_modules", ".venv", "cache", "temp"}
)
# 自动注入系统提示的内容必须有硬上限，否则每轮都会挤占对话预算。
MEMORY_CONTEXT_EXPERIENCE_LIMIT = 3
MEMORY_CONTEXT_FAILURE_LIMIT = 3
MEMORY_CONTEXT_PREFERENCE_LIMIT = 10
MEMORY_CONTEXT_STEP_LIMIT = 4
MEMORY_CONTEXT_STEP_CHARS = 80
MEMORY_CONTEXT_REASON_CHARS = 120
MEMORY_CONTEXT_SUMMARY_CHARS = 100
MEMORY_CONTEXT_PREFERENCE_CHARS = 120
# 这些词在经验记录里几乎必然出现，当检索词只会误命中，直接排除。
CONTEXT_STOPWORDS = frozenset(
    {
        "帮我", "我的", "我想", "我要", "我们", "你们", "这个", "那个",
        "现在", "当前", "怎么", "如何", "什么", "能不能", "可以", "麻烦",
        "请问", "一下", "一点", "修改", "改成", "改到", "数值", "数字",
        "游戏", "里面", "还是", "然后", "就是", "不是", "已经", "没有",
        "一个", "自己", "时候", "知道", "需要", "希望", "想要",
    }
)
CONTEXT_KEYWORD_MIN = 2
CONTEXT_KEYWORD_MAX = 4
# 经验步骤常自带「1. 」前缀，再补一层编号会变成「1. 1. 」。
STEP_NUMBER_PATTERN = re.compile(r"^\d+[.、．)）]\s*")


def _trial_key(definition: ModifierDefinition) -> str:
    """同一字段与类型的试用归为一组，游戏和版本另行隔离。"""
    return json.dumps(
        [sorted(field.label.casefold() for field in definition.fields),
         sorted(binding.memory_type.value for binding in definition.bindings)],
        ensure_ascii=False,
    )


def _file_version(path: Path) -> tuple:
    if path.resolve() != path:
        raise ValueError("文件位置已改变，请重新检查路径")
    if not path.exists():
        return ()
    if path.is_dir():
        return tuple(sorted(
            (str(child.relative_to(path)), child.stat().st_mtime_ns, child.stat().st_size)
            for child in path.rglob("*")
        ))
    with path.open("rb") as stream:
        return (file_digest(stream, "sha256").digest(),)


def _extract_context_keywords(text: str) -> list[str]:
    """从玩家输入里切出可用于检索的短词，返回去重后的候选列表。"""
    candidates: list[str] = []
    for chunk in re.split(r"[^\w]+", text.casefold()):
        if not chunk or chunk.isdigit():
            continue
        if chunk.isascii():
            if len(chunk) >= CONTEXT_KEYWORD_MIN:
                candidates.append(chunk)
            continue
        for size in range(CONTEXT_KEYWORD_MAX, CONTEXT_KEYWORD_MIN - 1, -1):
            for start in range(len(chunk) - size + 1):
                piece = chunk[start : start + size]
                if piece not in CONTEXT_STOPWORDS and not piece.isdigit():
                    candidates.append(piece)
    ordered: list[str] = []
    seen: set[str] = set()
    for item in candidates:
        if item not in seen:
            seen.add(item)
            ordered.append(item)
    return ordered


def _matches_context_keywords(record: ExperienceRecord, keywords: list[str]) -> bool:
    """判断一条经验是否命中检索词，返回布尔值。

    只在任务名、游戏名和标签里找命中。步骤和成功原因几乎每篇都含「数值」
    「扫描」这类词，拿它们做匹配会把无关经验也判成相关。
    """
    haystack = "\n".join(
        [
            record.task,
            record.game_name,
            " ".join(record.tags),
        ]
    ).casefold()
    return any(keyword in haystack for keyword in keywords)


def _matches_failure_keywords(record: FailureRecord, keywords: list[str]) -> bool:
    """判断一条失败记录是否和本轮目标相关，返回布尔值。"""
    haystack = "\n".join(
        [
            record.game_name,
            record.cause_label,
            record.summary,
        ]
    ).casefold()
    return any(keyword in haystack for keyword in keywords)


@dataclass(frozen=True, slots=True)
class _EffectCheck:
    process: tuple[int | None, float | None]
    intent: str
    id: str = field(default_factory=new_id)
    ready: bool = False


def modifier_type_for(memory_type: MemoryValueType) -> ModifierValueType:
    """把内存数值类型转换为界面输入类型，返回对应枚举。"""
    if memory_type in (MemoryValueType.INT32, MemoryValueType.INT64):
        return ModifierValueType.INTEGER
    return ModifierValueType.FLOAT


def pointer_size_for(status: GameRuntimeStatus) -> int:
    """按进程架构选择指针宽度，返回 4 或 8。"""
    architecture = (status.architecture or "").casefold()
    return 4 if architecture in {"x86", "i386"} else 8


def preferred_memory_type(engine: str) -> MemoryValueType:
    """根据游戏引擎选择首选数值类型，返回推荐内存类型。"""
    normalized = engine.casefold()
    if "löve" in normalized or "lua" in normalized:
        return MemoryValueType.DOUBLE
    if "unity" in normalized:
        return MemoryValueType.FLOAT
    if "godot" in normalized:
        return MemoryValueType.INT64
    return MemoryValueType.INT32


class GameToolService:
    """为当前游戏会话提供可被 AI 工具调用的核心修改流程。"""

    def __init__(
        self,
        workspace: GameWorkspace,
        runtime: GameRuntimeProbe,
        memory: ProcessMemoryAccess,
        scan_sessions: ScanSessionRepository,
        modifiers: ModifierRepository,
        engine: ModificationEngine,
        experiences: ExperienceRepository,
        locators: AddressLocatorProvider | None = None,
        files: FileModifierService | None = None,
        support: GameSupportInspector | None = None,
        saves: SaveLocator | None = None,
        identity: GameIdentityProvider | None = None,
        failures: FailureMemoryRepository | None = None,
        data_directory: Path | None = None,
        analysis: AnalysisService | None = None,
        preferences: UserPreferenceStore | None = None,
        search: WebSearchService | None = None,
    ) -> None:
        """注入游戏、运行时、内存、经验库和可选后端，初始化后返回空。"""
        self.workspace = workspace
        self._runtime = runtime
        self._memory = memory
        self._scan_sessions = scan_sessions
        self._modifiers = modifiers
        self._engine = engine
        self._experiences = experiences
        self._locators = locators
        self._files = files
        self._support = support
        self._saves = saves
        self._identity = identity
        self._failures = failures
        self._data_directory = data_directory
        self._analysis = analysis
        self._preferences = preferences
        self._search = search
        self._inspected = False
        self._planned = False
        self._route_failures: dict[str, int] = {}
        self._alternate_baselines: dict[
            str, tuple[MemoryValueType, tuple[int, ...]]
        ] = {}
        self._support_report: GameSupportReport | None = None
        self._profile: GameProfile | None = None
        self._route_plan: RoutePlan | None = None
        self._effect_checks: dict[str, _EffectCheck] = {}
        self._effect_lock = Lock()

    def mark_inspected(self) -> None:
        """记录本局已经做过游戏侦察，完成后返回空。"""
        self._inspected = True

    def mark_planned(self) -> None:
        """记录本局已经看过路线清单，完成后返回空。"""
        self._planned = True

    def _require_reconnaissance(self) -> None:
        """要求先侦察再看路线，未完成时抛出带下一步的错误。"""
        if self._inspected and self._planned:
            return
        missing: list[str] = []
        if not self._inspected:
            missing.append("inspect_game")
        if not self._planned:
            missing.append("plan_route")
        raise ToolError(
            ToolStatus.NEED_OBSERVATION,
            "还没看清这款游戏就开始扫描，很容易白试一轮",
            f"请先调用 {' 和 '.join(missing)}，确认数据可能在哪，再开始扫描",
        )

    def _require_route(self, route: str) -> None:
        """要求当前路线还没被判死，已耗尽时抛出换路建议。"""
        used = self._route_failures.get(route, 0)
        if used < MAX_ROUTE_FAILURES:
            return
        raise ToolError(
            ToolStatus.UNSUPPORTED,
            f"这条路已经连续失败 {used} 次，继续试大概率还是同样的结果",
            "换一条路线：存档、资源包、官方模组或外部分析，不要再重复同一招",
        )

    def note_route_outcome(self, route: str, success: bool) -> None:
        """记录一次路线尝试的成败，失败会累加计数。"""
        if success:
            self._route_failures[route] = 0
            return
        self._route_failures[route] = self._route_failures.get(route, 0) + 1

    @property
    def data_directory(self) -> Path | None:
        """返回本工具的数据目录，未配置时返回空值。"""
        return self._data_directory

    def search_game_info(self, query: str, limit: int = 5) -> str:
        """检索游戏的公开资料，返回整理后的文本。"""
        if self._search is None or not self._search.available:
            raise ToolError(
                ToolStatus.UNSUPPORTED,
                "当前没有可用的联网检索能力",
                "跳过查资料，按引擎惯例判断类型，并用游戏内实际数值验证",
            )
        try:
            results = self._search.search(query, limit)
        except (ValueError, OSError) as error:
            raise ToolError(
                ToolStatus.UNSUPPORTED,
                str(error),
                "联网不可用，跳过查资料，直接用引擎惯例判断类型",
            ) from None
        return WebSearchService.format_results(query, results)

    def game_support(self) -> GameSupportReport:
        """判断当前游戏是否属于支持范围，返回可行性结论。"""
        if self._support is None:
            return GameSupportReport(verdict=SupportVerdict.OFFLINE_LIKELY)
        if self._support_report is None:
            self._support_report = self._support.inspect(self.workspace.directory)
        return self._support_report

    def game_profile(self) -> GameProfile:
        """汇总引擎、支持范围、存档和配置文件，返回游戏画像。"""
        if self._profile is not None:
            return self._profile
        identity: GameIdentity | None = None
        if self._identity is not None:
            try:
                identity = self._identity.inspect(self.workspace)
            except (OSError, RuntimeError, ValueError):
                identity = None
        config_files: tuple[str, ...] = ()
        if self._files is not None:
            try:
                config_files = tuple(
                    path for path, _size in self.list_config_files(limit=20)
                )
            except (ValueError, RuntimeError, OSError):
                config_files = ()
        saves = self._saves.find(self.workspace) if self._saves is not None else ()
        if self._files is not None and saves:
            # 只把侦察到的存档目录登记为可写根，写入时仍然逐次核对归属。
            counts = Counter(item.kind for item in saves)
            roots = {item.location: item.path for item in saves}
            # 老会话用类别作为位置。只有类别唯一时才能确定它指向哪份存档。
            roots.update(
                {item.kind.value: item.path for item in saves if counts[item.kind] == 1}
            )
            self._files.register_save_roots(roots)
        self._profile = GameProfile(
            name=self.workspace.name,
            engine=identity.engine if identity is not None else "未知",
            executable_name=identity.executable_name if identity is not None else "",
            executable_sha256=(
                identity.executable_sha256 if identity is not None else ""
            ),
            support=self.game_support(),
            save_candidates=tuple(saves),
            install_config_files=config_files,
            adapter_available=self._adapter_available(identity),
            asset_bundles=scan_asset_containers(self.workspace.directory),
            mod_support=detect_mod_support(
                (self.workspace.directory, *(item.path for item in saves))
            ),
            external_tools=detect_available(self._data_directory),
        )
        return self._profile

    def route_plan(self) -> RoutePlan:
        """根据游戏画像给出建议路线，返回计划。"""
        if self._route_plan is None:
            self._route_plan = plan_route(self.game_profile())
        return self._route_plan

    def route_catalogue(self) -> RouteCatalogue:
        """列出当前游戏的全部可选路线，返回候选清单。"""
        return route_catalogue(self.game_profile())

    def _adapter_available(self, identity: GameIdentity | None) -> bool:
        """判断当前游戏是否有内置语义适配器，返回布尔值。"""
        if identity is None or not identity.executable_name or self._locators is None:
            return False
        reader = getattr(self._locators, "game_adapter_note", None)
        if not callable(reader):
            return False
        try:
            return bool(reader(identity.executable_name, identity.executable_sha256))
        except (OSError, RuntimeError, ValueError):
            return False

    def game_status(self) -> GameRuntimeStatus:
        """检查当前游戏进程，并返回运行状态。"""
        return self._runtime.inspect(self.workspace)

    def require_running_process(self) -> GameRuntimeStatus:
        """要求游戏正在运行，返回状态，未运行时抛出异常。"""
        status = self.game_status()
        if not status.running or status.process_id is None:
            raise ToolError(
                ToolStatus.STALE_CONTEXT,
                status.message or "游戏尚未运行",
                "请让玩家先启动游戏并进入一局，等到要修改的数值显示在画面上再继续",
            )
        return status

    def scan_value(
        self,
        value_type: str,
        raw_value: str,
        max_results: int = DEFAULT_SCAN_RESULTS,
    ) -> ScanSession:
        """扫描当前游戏数值并保存候选，返回本次扫描会话。"""
        self._require_reconnaissance()
        self._require_route(ROUTE_MEMORY)
        status = self.require_running_process()
        auto_selected = value_type == "auto"
        if auto_selected:
            memory_type = preferred_memory_type(status.engine)
        else:
            try:
                memory_type = MemoryValueType(value_type)
            except ValueError:
                raise ValueError(
                    "数值类型只支持 auto、int32、int64、float、double"
                ) from None
        target_value = parse_memory_value(memory_type, raw_value)
        candidates = self._memory.scan(
            status.process_id or 0,
            memory_type,
            target_value,
            max(1, min(max_results, MAX_SCAN_RESULTS)),
        )
        session = ScanSession(
            workspace_id=self.workspace.id,
            process_id=status.process_id or 0,
            value_type=memory_type,
            target_value=target_value,
            candidates=tuple(candidates),
            process_created_at=status.process_created_at,
        )
        if auto_selected:
            # auto 选的类型未必对（例如 Godot 默认 int64，实际常是 int32）。
            # 趁值还没变，先把另一种类型的候选记下来，筛选取空时可以直接换。
            self._remember_alternate_baseline(
                status, memory_type, target_value, session
            )
        self._scan_sessions.save(session)
        self.note_route_outcome(ROUTE_MEMORY, bool(candidates))
        return session

    def _remember_alternate_baseline(
        self,
        status: GameRuntimeStatus,
        memory_type: MemoryValueType,
        target_value: int | float,
        session: ScanSession,
    ) -> None:
        """在 int32 与 int64 之间记录另一种类型的候选基线。"""
        if memory_type is MemoryValueType.INT64:
            alternate = MemoryValueType.INT32
        elif memory_type is MemoryValueType.INT32:
            alternate = MemoryValueType.INT64
        else:
            return
        try:
            found = self._memory.scan(
                status.process_id or 0,
                alternate,
                int(target_value),
                max_results=MAX_SCAN_RESULTS,
            )
        except (ValueError, RuntimeError, OSError, OverflowError):
            return
        if found:
            self._alternate_baselines[session.id] = (
                alternate,
                tuple(item.address for item in found),
            )

    def refine_scan(self, session_id: str, raw_value: str) -> ScanSession:
        """用新数值缩小候选范围，返回更新后的扫描会话。"""
        self._require_route(ROUTE_MEMORY)
        session = self._get_session(session_id)
        if len(session.candidates) > MAX_REFINEMENT_CANDIDATES:
            raise ToolError(
                ToolStatus.AMBIGUOUS,
                "当前数值候选过多，无法有效筛选",
                "请让玩家照常花费或获得这个数值，改变之后告诉我现在是多少，再重新筛选",
            )
        status = self.require_running_process()
        self._require_session_process(session, status)
        target_value = parse_memory_value(session.value_type, raw_value)
        candidates = self._memory.refine(
            session.process_id,
            session.value_type,
            target_value,
            [candidate.address for candidate in session.candidates],
        )
        if not candidates:
            # 归零通常意味着类型选错了（例如 Godot 默认取 int64，实际是 int32）。
            # 扫描时已经顺手存了另一种类型的基线，这里直接拿它重新筛选。
            switched = self._refine_from_baseline(session, target_value)
            if switched is not None:
                self._scan_sessions.save(switched)
                self.note_route_outcome(ROUTE_MEMORY, True)
                return switched
        updated = replace(session, target_value=target_value, candidates=tuple(candidates))
        self._scan_sessions.save(updated)
        self.note_route_outcome(ROUTE_MEMORY, bool(candidates))
        return updated

    def _refine_from_baseline(
        self,
        session: ScanSession,
        target_value: int | float,
    ) -> ScanSession | None:
        """用扫描时存下的另一种类型基线重新筛选，返回收敛的会话。

        之所以要基线而不是重扫：数值已经变了，再用旧值扫描是扫不到的，
        必须在值还没变的时候就记下另一套候选。
        """
        baseline = self._alternate_baselines.get(session.id)
        if baseline is None:
            return None
        memory_type, addresses = baseline
        if not addresses:
            return None
        wanted = (
            int(target_value) if "int" in memory_type.value else float(target_value)
        )
        try:
            survivors = self._memory.refine(
                session.process_id,
                memory_type,
                wanted,
                list(addresses),
            )
        except (ValueError, RuntimeError, OSError, OverflowError):
            return None
        if not survivors:
            return None
        return replace(
            session,
            value_type=memory_type,
            target_value=wanted,
            candidates=tuple(survivors),
        )

    def read_scan(self, session_id: str) -> list[ScanCandidate]:
        """读取扫描候选地址的当前值，并返回地址列表。"""
        session = self._get_session(session_id)
        status = self.require_running_process()
        self._require_session_process(session, status)
        return self._memory.read(
            session.process_id,
            session.value_type,
            [candidate.address for candidate in session.candidates],
        )

    def create_modifier(
        self,
        session_id: str,
        field_key: str,
        label: str,
        modifier_name: str = "",
        description: str = "",
    ) -> ModifierDefinition:
        """从扫描会话生成并保存修改器，返回修改器定义。"""
        report = self.game_support()
        if report.verdict is SupportVerdict.REFUSED:
            raise ToolError(
                ToolStatus.UNSUPPORTED,
                report.summary,
                "请直接告诉玩家这款游戏不支持修改，不要继续扫描",
            )
        session = self._get_session(session_id)
        status = self.require_running_process()
        self._require_session_process(session, status)
        if not session.candidates:
            raise ToolError(
                ToolStatus.NEED_OBSERVATION,
                "当前没有候选地址",
                "请让玩家确认数值仍显示在画面上，重新扫描当前值并继续筛选",
            )
        if len(session.candidates) > MAX_BINDING_ADDRESSES:
            raise ToolError(
                ToolStatus.AMBIGUOUS,
                f"候选地址还有 {len(session.candidates)} 个，超过单字段上限 {MAX_BINDING_ADDRESSES}",
                "请让玩家照常改变一次数值，继续筛选到唯一候选",
            )
        key = field_key.strip()
        field_label = label.strip()
        if not key or not field_label:
            raise ValueError("字段标识和显示名称不能为空")

        address = session.candidates[0].address
        for previous in self.list_modifiers():
            if (
                previous.effect_status is EffectStatus.INEFFECTIVE
                and previous.process_id == status.process_id
                and previous.process_created_at == status.process_created_at
                and any(item.key == key or item.label == field_label for item in previous.fields)
                and any(
                    binding.memory_type is session.value_type and address in binding.addresses
                    for binding in previous.bindings
                )
            ):
                raise ToolError(
                    ToolStatus.NEED_OBSERVATION,
                    "这个候选已经试过，游戏内无效果",
                    "请换一种现有路线或重新定位，避免再次写入同一个候选",
                )

        field = ModifierField(
            key=key,
            label=field_label,
            value_type=modifier_type_for(session.value_type),
            description=description.strip(),
        )
        locator_candidates = self._build_locator_candidates(
            status,
            session.value_type,
            tuple(candidate.address for candidate in session.candidates),
            key,
            field_label,
        )
        process_key = status.process_key()
        has_complete_rules = bool(
            process_key
            and locator_candidates
            and all(candidate.locators for candidate in locator_candidates)
        )
        if persistent_required() and not has_complete_rules:
            reason = "无法确认游戏启动身份" if not process_key else "没有找到可跨重启复用的定位规则"
            raise ToolError(
                ToolStatus.NO_PERSISTENT_RULE,
                f"{reason}，未生成临时修改器",
                "保持持久模式，不要重复提交同一候选。检查同一目标的存档、资源或官方模组路线，"
                "没有合适路线时如实说明原因。",
            )
        adapter_note = "" if has_complete_rules else self._adapter_note(status)
        binding = ModifierBinding(
            field_key=key,
            addresses=tuple(candidate.address for candidate in session.candidates),
            memory_type=session.value_type,
            candidates=locator_candidates,
        )
        definition = ModifierDefinition(
            workspace_id=self.workspace.id,
            name=modifier_name.strip() or f"{self.workspace.name}修改器",
            fields=(field,),
            bindings=(binding,),
            process_id=session.process_id,
            process_created_at=status.process_created_at,
            executable_path=(
                str(status.executable_path.resolve()) if status.executable_path else ""
            ),
            executable_sha256=status.executable_sha256,
            persistence_status=(
                PersistenceStatus.CANDIDATE
                if has_complete_rules
                else PersistenceStatus.TEMPORARY
            ),
            origin_process_key=process_key,
            last_error=adapter_note,
        )
        self._modifiers.save(definition)
        return definition

    def _adapter_note(self, status: GameRuntimeStatus) -> str:
        """读取当前游戏适配器的可用性说明，没有适配器时返回空文本。"""
        if self._locators is None or status.executable_path is None:
            return ""
        reader = getattr(self._locators, "game_adapter_note", None)
        if not callable(reader):
            return ""
        try:
            return reader(status.executable_path.name, status.executable_sha256 or "")
        except (OSError, RuntimeError, ValueError):
            return ""

    def list_modifiers(self) -> list[ModifierDefinition]:
        """读取当前游戏已有修改器，并返回修改器列表。"""
        return self._modifiers.list_for_workspace(self.workspace.id)

    def rename_modifier(self, modifier_id: str, name: str) -> ModifierDefinition:
        name = name.strip()
        if not name or len(name) > 60 or not name.isprintable():
            raise ValueError("名称需为 1 到 60 个可显示字符")
        item = self._modifiers.get(modifier_id)
        if item is None or item.workspace_id != self.workspace.id:
            raise ValueError("找不到本游戏的修改器")
        updated = replace(item, name=name)
        self._modifiers.save(updated)
        return updated

    def delete_modifier(self, modifier_id: str) -> None:
        with self._effect_lock:
            if not self._modifiers.delete(self.workspace.id, modifier_id):
                raise ValueError("找不到本游戏的修改器")
            self._effect_checks.pop(modifier_id, None)

    def progress_snapshot(self) -> dict[str, object]:
        """汇总本会话已经确定的进度事实，返回可供任务状态记录的字段。"""
        plan = self._route_plan
        route = ""
        if plan is not None:
            route = str(getattr(plan.route, "value", plan.route))
        tried = tuple(
            route_name
            for route_name, count in sorted(self._route_failures.items())
            if count > 0
        )
        return {
            "inspected": self._inspected,
            "planned": self._planned,
            "route": route,
            "scan_summary": self.latest_scan_summary(),
            "tried_routes": tried,
        }

    def latest_scan_summary(self) -> str:
        """返回上次未完成扫描的可读提示，没有可恢复会话时返回空文本。"""
        reader = getattr(self._scan_sessions, "latest_for_workspace", None)
        if not callable(reader):
            return ""
        try:
            session = reader(self.workspace.id)
        except (ValueError, RuntimeError, OSError):
            return ""
        if session is None or not session.candidates:
            return ""
        return (
            f"上次的扫描还留着：{session.value_type.value} 数值 "
            f"{session.target_value}，候选 {len(session.candidates)} 个。"
            "如果游戏还是同一个进程，直接告诉我这个数值现在是多少，我接着往下筛。"
        )

    def resume_last_scan(self) -> ScanSession:
        """取回上次未完成的扫描会话，返回会话，没有时抛出异常。"""
        reader = getattr(self._scan_sessions, "latest_for_workspace", None)
        if not callable(reader):
            raise ToolError(
                ToolStatus.STALE_CONTEXT,
                "当前没有可接着用的扫描",
                "请让玩家确认画面当前值，重新扫描一次",
            )
        try:
            session = reader(self.workspace.id)
        except (ValueError, RuntimeError, OSError):
            session = None
        if session is None or not session.candidates:
            raise ToolError(
                ToolStatus.STALE_CONTEXT,
                "没有找到可以接着用的扫描记录",
                "请让玩家确认画面上这个数值现在是多少，重新开始一次扫描",
            )
        return session

    def start_new_goal(self) -> int:
        """清除上一目标的临时状态，保留同一局的修改器。"""
        self._inspected = self._planned = False
        self._route_failures.clear()
        self._alternate_baselines.clear()
        self._route_plan = None
        self._profile = None
        self._support_report = None
        if self._files is not None:
            self._files.register_save_roots({})
        return self._scan_sessions.clear_for_workspace(self.workspace.id)

    def start_new_run(self) -> tuple[int, int]:
        """新局额外清理上一局的试用状态和临时修改器。"""
        with self._effect_lock:
            self._effect_checks.clear()
        cleared_scans = self.start_new_goal()
        cleared_modifiers = self._modifiers.reset_for_new_run(self.workspace.id)
        return cleared_scans, cleared_modifiers

    def list_config_files(self, limit: int = 30) -> tuple[tuple[str, int], ...]:
        """列出游戏目录下可编辑的文本文件，返回相对路径和字节数。"""
        if self._files is None:
            raise ToolError(
                ToolStatus.UNSUPPORTED,
                "当前没有可用的存档或配置文件后端",
                "请改用内存扫描路线，或先确认游戏目录下确实存在可编辑的存档",
            )
        root = self.workspace.directory.resolve()
        results: list[tuple[str, int]] = []
        scanned = 0
        stack = [root]
        while stack and scanned < MAX_CONFIG_SCAN_ENTRIES:
            current = stack.pop()
            try:
                entries = list(current.iterdir())
            except OSError:
                continue
            for entry in entries:
                scanned += 1
                if scanned >= MAX_CONFIG_SCAN_ENTRIES:
                    break
                try:
                    if entry.is_dir():
                        if entry.name.casefold() not in SKIPPED_DIRECTORIES:
                            stack.append(entry)
                        continue
                    if entry.suffix.casefold() not in CONFIG_SUFFIXES:
                        continue
                    size = entry.stat().st_size
                except OSError:
                    continue
                if size == 0 or size > MAX_CONFIG_FILE_BYTES:
                    continue
                results.append((str(entry.relative_to(root)).replace("\\", "/"), size))
            if len(results) >= limit:
                break
        results.sort(key=lambda item: item[1])
        return tuple(results[:limit])

    def find_file_fields(
        self, relative_path: str, file_format: str, current_value: str, location: str = ROOT_INSTALL,
    ) -> tuple[tuple[str, ModifierValueType], ...]:
        """从已限定位置中的一个明文文件寻找与画面相同的数值。"""
        parsed_format = FileFormat(file_format.strip().casefold())
        try:
            number: int | float = int(current_value)
        except ValueError:
            number = float(current_value)
        if isinstance(number, float) and not math.isfinite(number):
            raise ValueError("请输入有限的当前数值")
        return self._require_files().find_numeric_fields(
            relative_path, parsed_format, number, location.strip().casefold() or ROOT_INSTALL,
        )

    def read_file_field(
        self,
        relative_path: str,
        file_format: str,
        selector: str,
        value_type: str = "integer",
        location: str = ROOT_INSTALL,
    ) -> ModifierScalar:
        """读取存档或配置文件里的字段当前值，返回数值。"""
        binding = self._file_binding(
            relative_path, file_format, selector, value_type, location
        )
        return self._require_files().read_current(binding)

    def preview_file_change(
        self,
        relative_path: str,
        file_format: str,
        selector: str,
        new_value: str,
        expected_current: str = "",
        value_type: str = "integer",
        location: str = ROOT_INSTALL,
    ) -> FileChangePreview:
        """生成文件修改预览，不写入磁盘，返回预览内容。"""
        binding = self._file_binding(
            relative_path, file_format, selector, value_type, location
        )
        expected = (
            self._parse_scalar(expected_current, binding.value_type)
            if expected_current.strip()
            else None
        )
        return self._require_files().preview(
            binding,
            self._parse_scalar(new_value, binding.value_type),
            expected,
        )

    def apply_file_change(
        self,
        relative_path: str,
        file_format: str,
        selector: str,
        new_value: str,
        expected_current: str,
        value_type: str = "integer",
        location: str = ROOT_INSTALL,
    ) -> FileChangeResult:
        """核对当前值后备份并写入文件，返回修改结果。"""
        binding = self._file_binding(
            relative_path, file_format, selector, value_type, location
        )
        if not expected_current.strip():
            raise ToolError(
                ToolStatus.NEED_OBSERVATION,
                "缺少文件中的当前值，无法确认这确实是同一个字段",
                "请让玩家说出这个数值现在的值，再提交修改",
            )
        files = self._require_files()
        value = self._parse_scalar(new_value, binding.value_type)
        expected = self._parse_scalar(expected_current, binding.value_type)
        preview = files.preview(binding, value, expected)
        self._approve_change(
            "修改存档或配置", preview.path,
            f"{'.'.join(preview.selector)}  {preview.old_value!r} → {value!r}\n\n{preview.diff_text}",
        )
        if files.resolve_path(binding) != preview.path:
            raise ValueError("存档路径发生变化，已取消写入")
        return files.apply(binding, value, preview.old_value, WriteChannel.AI_TOOL)

    def inspect_sqlite(
        self,
        relative_path: str,
        location: str = ROOT_INSTALL,
    ) -> SqliteDatabaseInfo:
        """只读探测 SQLite 存档结构，返回探测结果。"""
        return self._require_files().inspect_sqlite(relative_path, location)

    def read_sqlite_field(
        self,
        relative_path: str,
        table: str,
        column: str,
        key_value: str,
        key_column: str = "rowid",
        value_type: str = "integer",
        location: str = ROOT_INSTALL,
    ) -> ModifierScalar:
        """读取 SQLite 表字段当前值，返回数值。"""
        binding = self._sqlite_binding(
            relative_path,
            table,
            column,
            key_value,
            key_column,
            value_type,
            location,
        )
        return self._require_files().read_sqlite_field(binding)

    def preview_sqlite_change(
        self,
        relative_path: str,
        table: str,
        column: str,
        key_value: str,
        new_value: str,
        expected_current: str = "",
        key_column: str = "rowid",
        value_type: str = "integer",
        location: str = ROOT_INSTALL,
    ) -> FileChangePreview:
        """生成 SQLite 修改预览，不写库，返回预览内容。"""
        binding = self._sqlite_binding(
            relative_path,
            table,
            column,
            key_value,
            key_column,
            value_type,
            location,
        )
        expected = (
            self._parse_scalar(expected_current, binding.value_type)
            if expected_current.strip()
            else None
        )
        return self._require_files().preview_sqlite_change(
            binding,
            self._parse_scalar(new_value, binding.value_type),
            expected,
        )

    def apply_sqlite_change(
        self,
        relative_path: str,
        table: str,
        column: str,
        key_value: str,
        new_value: str,
        expected_current: str,
        key_column: str = "rowid",
        value_type: str = "integer",
        location: str = ROOT_INSTALL,
    ) -> FileChangeResult:
        """核对当前值后备份整库并更新字段，返回修改结果。"""
        binding = self._sqlite_binding(
            relative_path,
            table,
            column,
            key_value,
            key_column,
            value_type,
            location,
        )
        if not expected_current.strip():
            raise ToolError(
                ToolStatus.NEED_OBSERVATION,
                "缺少数据库里的当前值，无法确认改的是同一行同一个字段",
                "请先让玩家确认这个数值现在是多少，再提交修改",
            )
        files = self._require_files()
        value = self._parse_scalar(new_value, binding.value_type)
        expected = self._parse_scalar(expected_current, binding.value_type)
        preview = files.preview_sqlite_change(binding, value, expected)
        wal = preview.path.with_name(preview.path.name + "-wal")
        self._approve_change("修改 SQLite 存档", preview.path, preview.diff_text, wal)
        if files.resolve_target(binding.relative_path, binding.root) != preview.path:
            raise ValueError("数据库路径发生变化，已取消写入")
        return files.apply_sqlite_change(binding, value, preview.old_value, WriteChannel.AI_TOOL)

    def _sqlite_binding(
        self,
        relative_path: str,
        table: str,
        column: str,
        key_value: str,
        key_column: str,
        value_type: str,
        location: str,
    ) -> SqliteFieldBinding:
        """把工具参数转换为 SQLite 字段绑定，参数非法时抛出异常。"""
        try:
            parsed_type = ModifierValueType(value_type.strip().casefold())
        except ValueError:
            raise ToolError(
                ToolStatus.INVALID_INPUT,
                "字段类型只支持 integer、float、boolean、string",
                "请按数据库里实际的数值类型传参",
            ) from None
        binding = SqliteFieldBinding(
            relative_path=relative_path,
            table=table.strip(),
            column=column.strip(),
            value_type=parsed_type,
            key_column=key_column.strip() or "rowid",
            key_value=str(key_value).strip(),
            root=location.strip().casefold() or ROOT_INSTALL,
        )
        binding.validate()
        return binding

    def inspect_asset_container(
        self,
        relative_path: str,
        location: str = ROOT_INSTALL,
        limit: int = 60,
    ) -> tuple[str, ...]:
        """列出资源容器里的条目，返回路径元组。"""
        path = self._asset_path(relative_path, location)
        if not path.is_file():
            raise ToolError(
                ToolStatus.NEED_OBSERVATION,
                f"没有找到文件：{relative_path}",
                "请确认这个路径来自 inspect_game 报告的资源容器",
            )
        if self._analysis is None:
            raise ToolError(
                ToolStatus.UNSUPPORTED,
                "当前没有可用的资源分析后端",
                "请让玩家按 外部工具说明.md 安装分析工具，或改走其他路线",
            )
        try:
            return self._analysis.list_entries(path, limit)
        except ValueError as error:
            raise ToolError(
                ToolStatus.UNSUPPORTED,
                str(error),
                "这条资源路线走不通，换别的路线，不要反复尝试同一个容器",
            ) from None

    def read_asset_text(
        self,
        relative_path: str,
        entry: str,
        location: str = ROOT_INSTALL,
        max_bytes: int = 262_144,
    ) -> str:
        """读取资源容器里的文本条目，返回内容。"""
        path = self._asset_path(relative_path, location)
        if not path.is_file():
            raise ToolError(
                ToolStatus.NEED_OBSERVATION,
                f"没有找到文件：{relative_path}",
                "请先用 inspect_asset_container 确认容器里有哪些条目",
            )
        if self._analysis is None:
            raise ToolError(
                ToolStatus.UNSUPPORTED,
                "当前没有可用的资源分析后端",
                "请让玩家按 外部工具说明.md 安装分析工具",
            )
        try:
            return self._analysis.read_text(path, entry, max_bytes)
        except ValueError as error:
            raise ToolError(
                ToolStatus.INVALID_INPUT,
                str(error),
                "请从 inspect_asset_container 的结果里挑一个文本类条目",
            ) from None

    def apply_asset_rule(
        self,
        container: str,
        entry: str,
        find: str,
        replace: str,
    ) -> AssetPatchResult:
        """把资源容器里的一段原文替换掉，返回修改结果。"""
        patch = AssetRulePatch(
            container=container,
            entry=entry,
            original_fragment=find,
            replacement=replace,
        )
        try:
            patch.validate()
        except ValueError as error:
            raise ToolError(
                ToolStatus.INVALID_INPUT,
                str(error),
                "请按 read_asset_text 读到的原文填写替换片段",
            ) from None
        self._require_route(ROUTE_ASSET)
        self._approve_change(
            "替换资源规则", self._asset_path(container, ROOT_INSTALL),
            f"基于原始备份重新生成资源包，之前对该包的改动会被替换。\n{entry}\n- {find}\n+ {replace}",
        )
        patcher = AssetRulePatcher(UnityPyCodec(), ensure_closed=self._require_game_closed)
        try:
            result = patcher.apply(self.workspace.directory, patch)
        except ValueError as error:
            self.note_route_outcome(ROUTE_ASSET, False)
            raise ToolError(
                ToolStatus.WRITE_FAILED,
                str(error),
                "不要重复提交同一份改动；读回原文确认片段唯一后再试",
            ) from None
        self.note_route_outcome(ROUTE_ASSET, True)
        return result

    def restore_asset_rule(self, container: str) -> AssetPatchResult:
        """把资源容器还原成修改前的原始版本，返回还原结果。"""
        patcher = AssetRulePatcher(UnityPyCodec(), ensure_closed=self._require_game_closed)
        self._approve_change(
            "还原资源包", self._asset_path(container, ROOT_INSTALL),
            "将当前资源包替换成首次修改前的备份，清除对该资源包的修改。",
        )
        try:
            return patcher.restore(self.workspace.directory, container)
        except ValueError as error:
            raise ToolError(
                ToolStatus.WRITE_FAILED,
                str(error),
                "确认游戏已退出后重试；仍失败就让玩家用游戏平台校验文件",
            ) from None

    def install_game_mod(
        self,
        mods_directory: str,
        folder: str,
        display_name: str,
        description: str,
        files_json: str,
        location: str = ROOT_INSTALL,
    ) -> Path:
        """在游戏模组目录安装本地模组，返回模组目录。

        ``location`` 与文件路线一致：模组放在游戏目录外的用户数据里时，
        需要先由侦察阶段登记该根目录，再传对应的 location。
        """
        files = self._parse_mod_files(files_json)
        if not self._looks_like_mods_directory(mods_directory):
            raise ToolError(
                ToolStatus.INVALID_INPUT,
                f"{mods_directory} 看起来不是模组目录",
                "模组目录名需要包含 mod、mods 或 plugins，"
                "请先确认游戏官方文档里加载模组的实际路径",
            )
        package = GameModPackage(
            folder=folder,
            display_name=display_name,
            description=description,
            owner=MOD_OWNER,
            files=files,
        )
        try:
            package.validate()
        except ValueError as error:
            raise ToolError(
                ToolStatus.INVALID_INPUT,
                str(error),
                "模组文件路径必须都在模组目录内",
            ) from None
        target = self._asset_path(mods_directory, location)
        detail = "\n\n".join(f"{name}\n{content}" for name, content in files)
        self._approve_change("安装或更新模组", target / folder, detail)
        try:
            return ModInstaller().install(package, target)
        except (ValueError, OSError) as error:
            raise ToolError(
                ToolStatus.WRITE_FAILED,
                str(error),
                "确认游戏已退出，且模组目录里没有别人的同名内容",
            ) from None

    def uninstall_game_mod(
        self,
        mods_directory: str,
        folder: str,
        location: str = ROOT_INSTALL,
    ) -> bool:
        """卸载本工具安装的模组，返回是否真的删除。"""
        package = GameModPackage(
            folder=folder,
            display_name=folder,
            description="",
            owner=MOD_OWNER,
            files=(("placeholder.txt", ""),),
        )
        target = self._asset_path(mods_directory, location)
        package.validate()
        self._approve_change(
            "卸载模组", target / folder, "将删除整个模组目录及其内容，此操作无法撤销。",
        )
        try:
            return ModInstaller().uninstall(package, target)
        except (ValueError, OSError) as error:
            raise ToolError(
                ToolStatus.WRITE_FAILED,
                str(error),
                "这个目录不属于本工具，不要手动删除别人的模组",
            ) from None

    def _approve_change(self, action: str, path: Path, detail: str, *related: Path) -> None:
        """展示本次实际参数，等待确认期间游戏或文件发生变化则中止。"""
        self._require_game_closed()
        before = [_file_version(item) for item in (path, *related)]
        require_confirmation(WritePreview(self.workspace.name, action, path, detail))
        self._require_game_closed()
        if [_file_version(item) for item in (path, *related)] != before:
            raise ToolError(ToolStatus.STALE_CONTEXT, "确认期间文件发生变化，请重新预览")

    def _require_game_closed(self) -> None:
        """要求游戏不在运行，运行中抛出带下一步的错误。"""
        if self._runtime is None:
            raise ToolError(ToolStatus.STALE_CONTEXT, "无法检查游戏是否退出，已停止写入")
        try:
            status = self._runtime.inspect(self.workspace)
        except (OSError, RuntimeError, ValueError) as error:
            raise ToolError(ToolStatus.STALE_CONTEXT, "无法检查游戏是否退出，已停止写入") from error
        if status.running:
            raise ToolError(
                ToolStatus.STALE_CONTEXT,
                "游戏正在运行，写入游戏文件前必须先退出游戏",
                "请让玩家保存并完全退出游戏，改完再启动",
            )

    @staticmethod
    def _looks_like_mods_directory(relative_path: str) -> bool:
        """判断路径名是否像模组目录，返回布尔值。"""
        lowered = relative_path.replace("\\", "/").rstrip("/").casefold()
        name = lowered.rsplit("/", 1)[-1]
        return any(marker in name for marker in ("mod", "plugin"))

    def _parse_mod_files(self, files_json: str) -> tuple[tuple[str, str], ...]:
        """把 JSON 描述解析成模组文件列表，返回元组。"""
        try:
            data = json.loads(files_json)
        except json.JSONDecodeError:
            raise ToolError(
                ToolStatus.INVALID_INPUT,
                "模组文件必须是 JSON 对象，形如 {\"路径\": \"内容\"}",
                "请先把文件内容整理成 JSON 再提交",
            ) from None
        if not isinstance(data, dict) or not data:
            raise ToolError(
                ToolStatus.INVALID_INPUT,
                "模组文件不能为空",
                "至少提供一个脚本文件",
            )
        files: list[tuple[str, str]] = []
        for name, content in data.items():
            if not isinstance(name, str) or not isinstance(content, str):
                raise ToolError(
                    ToolStatus.INVALID_INPUT,
                    "模组文件的路径和内容都必须是文本",
                    "请检查 JSON 里的键值是否都是字符串",
                )
            files.append((name, content))
        return tuple(files)

    def _asset_path(self, relative_path: str, location: str) -> Path:
        """把相对路径解析为可读的资源文件路径，越界时抛出异常。"""
        if self._files is not None:
            try:
                return self._files.resolve_target(relative_path, location)
            except ValueError as error:
                raise ToolError(
                    ToolStatus.NEED_OBSERVATION,
                    str(error),
                    "请先运行 inspect_game 确认这个位置，或改用安装目录内的路径",
                ) from None
        root = self.workspace.directory.resolve()
        target = (root / relative_path.replace("\\", "/")).resolve()
        if target != root and root not in target.parents:
            raise ToolError(
                ToolStatus.INVALID_INPUT,
                "文件路径超出了游戏目录",
                "请使用游戏目录内的相对路径",
            )
        return target

    def restore_file_backup(self, entry: WriteManifestEntry) -> Path:
        """桌面恢复入口，不注册为 AI 工具。"""
        self._require_game_closed()
        if not Path(entry.target_path).is_relative_to(self.workspace.directory.resolve()):
            self.game_profile()
        return self._require_files().restore_backup(entry, self._require_game_closed)

    def _require_files(self) -> FileModifierService:
        """要求文件后端可用，返回服务，未配置时抛出异常。"""
        if self._files is None:
            raise ToolError(
                ToolStatus.UNSUPPORTED,
                "当前没有可用的存档或配置文件后端",
                "请改用内存扫描路线",
            )
        return self._files

    def _file_binding(
        self,
        relative_path: str,
        file_format: str,
        selector: str,
        value_type: str,
        location: str = ROOT_INSTALL,
    ) -> FileFieldBinding:
        """把工具参数转换为文件字段绑定，参数非法时抛出异常。"""
        try:
            parsed_format = FileFormat(file_format.strip().casefold())
        except ValueError:
            raise ToolError(
                ToolStatus.INVALID_INPUT,
                "文件格式只支持 json 或 ini",
                "请按实际文件格式传参",
            ) from None
        try:
            parsed_type = ModifierValueType(value_type.strip().casefold())
        except ValueError:
            raise ToolError(
                ToolStatus.INVALID_INPUT,
                "字段类型只支持 integer、float、boolean、string",
                "请按文件里实际的数值类型传参",
            ) from None
        parts = tuple(
            part.strip()
            for part in selector.replace("|", ".").split(".")
            if part.strip()
        )
        if not parts:
            raise ToolError(
                ToolStatus.INVALID_INPUT,
                "字段路径不能为空",
                "JSON 用 player.money 这种形式，INI 用 Main.Speed 这种形式",
            )
        binding = FileFieldBinding(
            format=parsed_format,
            relative_path=relative_path,
            selector=parts,
            value_type=parsed_type,
            root=location.strip().casefold() or ROOT_INSTALL,
        )
        binding.validate()
        return binding

    def _parse_scalar(
        self,
        raw: str,
        value_type: ModifierValueType,
    ) -> ModifierScalar:
        """把玩家输入的文本转换为字段类型，非法时抛出异常。"""
        text = str(raw).strip()
        if value_type is ModifierValueType.INTEGER:
            try:
                return int(text, 10)
            except ValueError:
                raise ToolError(
                    ToolStatus.INVALID_INPUT,
                    f"{text!r} 不是整数",
                    "请让玩家确认这是一个整数后再试",
                ) from None
        if value_type is ModifierValueType.FLOAT:
            try:
                return float(text)
            except ValueError:
                raise ToolError(
                    ToolStatus.INVALID_INPUT,
                    f"{text!r} 不是数字",
                    "请让玩家确认这是一个数字后再试",
                ) from None
        if value_type is ModifierValueType.BOOLEAN:
            lowered = text.casefold()
            if lowered in {"true", "1", "yes", "on", "是"}:
                return True
            if lowered in {"false", "0", "no", "off", "否"}:
                return False
            raise ToolError(
                ToolStatus.INVALID_INPUT,
                f"{text!r} 不是布尔值",
                "请让玩家用 是 或 否 回答",
            )
        return text

    async def apply_modifier(
        self,
        modifier_id: str,
        values: Mapping[str, ModifierScalar],
        intent: str = "",
        success_reason: str = "",
        quiet: bool = False,
    ) -> ModificationResult:
        """应用用户数值，首次读回后等待玩家验证游戏内效果。"""
        definition = self._modifiers.get(modifier_id)
        if definition is None:
            raise ValueError("找不到这个修改器")
        if definition.workspace_id != self.workspace.id:
            raise ValueError("这个修改器不属于当前游戏")
        if persistent_required() and definition.persistence_status in (
            PersistenceStatus.TEMPORARY, PersistenceStatus.EXPIRED,
        ):
            raise ToolError(
                ToolStatus.NO_PERSISTENT_RULE,
                "持久模式不能应用临时或已失效的修改器，未写入",
                "选择可复用的规则或继续评估其他持久路线，不要降为单次修改",
            )
        if definition.effect_status is EffectStatus.INEFFECTIVE:
            raise ValueError("这个候选已确认无效果，请重新定位")
        if any(
            max(len(binding.addresses), len(binding.candidates)) > 1
            for binding in definition.bindings if binding.field_key in values
        ):
            raise ValueError("这个修改项还存在多个候选，请重新筛选到唯一候选")
        needs_check = definition.effect_status is EffectStatus.UNVERIFIED
        if quiet and needs_check:
            raise ValueError("请先确认游戏内效果，再使用锁定")
        definition.validate_partial_values(values)
        check = None
        if needs_check:
            status = self.game_status()
            check = _EffectCheck((status.process_id, status.process_created_at), intent)
            with self._effect_lock:
                previous = self._effect_checks.get(modifier_id)
                if previous is not None and not previous.ready:
                    raise ValueError("同一个修改项正在试用，请稍后再试")
                self._effect_checks[modifier_id] = check
        result = None
        try:
            result = await self._engine.apply(
                self.workspace,
                definition,
                values,
                WriteChannel.AI_TOOL,
                record_audit=not quiet,
            )
        finally:
            if check is not None:
                with self._effect_lock:
                    if self._effect_checks.get(modifier_id) is check:
                        if result is not None and result.success:
                            self._effect_checks[modifier_id] = replace(check, ready=True)
                            result = replace(result, effect_check_id=check.id)
                        else:
                            self._effect_checks.pop(modifier_id)
        return result

    def pending_effect_check_id(self, modifier_id: str) -> str | None:
        """读取当前可供玩家确认的试用标识。"""
        with self._effect_lock:
            check = self._effect_checks.get(modifier_id)
            return check.id if check is not None and check.ready else None

    def record_modifier_effect(
        self, modifier_id: str, check_id: str, effective: bool,
    ) -> ModifierValidationResult:
        """保存玩家对实际游戏效果的确认，防止重复确认旧写入。"""
        status = self.game_status()
        with self._effect_lock:
            check = self._effect_checks.get(modifier_id)
            if check is None or not check.ready or check.id != check_id:
                raise ValueError("这次试用记录已经过期，请重新试用")
            if not status.running or check.process != (status.process_id, status.process_created_at):
                self._effect_checks.pop(modifier_id)
                raise ValueError("游戏已退出或切换进程，请重新试用")
            definition = self._modifiers.get(modifier_id)
            if definition is None or definition.workspace_id != self.workspace.id:
                raise ValueError("找不到当前游戏的修改器")
            updated = replace(
                definition,
                effect_status=EffectStatus.CONFIRMED if effective else EffectStatus.INEFFECTIVE,
            )
            self._modifiers.save(updated)
            self._effect_checks.pop(modifier_id)

        message = "已确认游戏内生效" if effective else "已记录本次试用无效果，请继续查找其他候选"
        if effective:
            try:
                self._record_success(updated, check.intent)
            except (OSError, RuntimeError):
                message += "，经验库保存失败"
        elif self._failures is not None:
            try:
                self._failures.save(FailureRecord(
                    game_key=self._game_key(),
                    game_name=self.workspace.name,
                    engine=status.engine,
                    cause=FailureCause.NO_GAME_EFFECT,
                    summary=f"「{definition.name}」的候选写入后能读回，玩家实测游戏内无效果。",
                    attempted=("筛选到唯一候选后试用，并由玩家验证实际操作",),
                    executable_sha256=status.executable_sha256,
                    source="user_confirmed",
                    trial_key=_trial_key(definition),
                ))
            except (OSError, RuntimeError, ValueError):
                message += "，失败经验保存失败"
        return ModifierValidationResult(effective, message, updated)

    async def validate_persistent_modifier(
        self,
        modifier_id: str,
        current_values: Mapping[str, ModifierScalar],
    ) -> ModifierValidationResult:
        """用当前画面数值核对定位结果并更新验证次数，返回验证结果。"""
        definition = self._modifiers.get(modifier_id)
        if definition is None:
            raise ValueError("找不到这个修改器")
        if definition.workspace_id != self.workspace.id:
            raise ValueError("这个修改器不属于当前游戏")
        if definition.persistence_status is PersistenceStatus.TEMPORARY:
            raise ToolError(
                ToolStatus.UNSUPPORTED,
                "这个修改器只记录了本次进程的地址，不能跨重启验证",
                "请告诉玩家这个修改器只能在本局使用，重启后需要重新制作",
            )
        if self._locators is None:
            raise ToolError(
                ToolStatus.UNSUPPORTED,
                "当前运行环境没有可用的持久化定位能力",
                "请告知玩家这次只能在本局使用，重启后需要重新制作",
            )
        normalized_values = self._normalize_current_values(
            definition,
            current_values,
        )
        definition.validate_values(normalized_values)

        status = self.require_running_process()
        if definition.executable_sha256:
            if (
                not status.executable_sha256
                or status.executable_sha256.casefold()
                != definition.executable_sha256.casefold()
            ):
                raise ToolError(
                    ToolStatus.STALE_CONTEXT,
                    "游戏文件已经更新，旧定位规则不能继续使用",
                    "请按当前游戏版本重新制作一次修改器",
                )
        process_key = status.process_key()
        if not process_key:
            raise ToolError(
                ToolStatus.STALE_CONTEXT,
                "无法确认当前游戏启动身份",
                "请让玩家完全退出并重新启动游戏后再验证",
            )

        definition = self._ensure_game_locators(definition, status)
        resolved_bindings = tuple(
            self._resolve_binding(status.process_id or 0, binding)
            for binding in definition.bindings
        )
        for binding in resolved_bindings:
            read_back = self._memory.read(
                status.process_id or 0,
                binding.memory_type,
                binding.addresses,
            )
            expected = normalized_values.get(binding.field_key)
            if expected is None:
                continue
            if len(read_back) != len(binding.addresses) or any(
                not self._values_equal(binding.memory_type, candidate.value, expected)
                for candidate in read_back
            ):
                field = next(
                    (item for item in definition.fields if item.key == binding.field_key),
                    None,
                )
                label = field.label if field is not None else binding.field_key
                raise ToolError(
                    ToolStatus.NEED_OBSERVATION,
                    f"当前画面中的{label}与定位结果不一致",
                    f"请让玩家确认画面上{label}的当前值后重新验证；不会写入旧地址",
                )

        verified = list(definition.verified_processes)
        counted = process_key != definition.origin_process_key and process_key not in verified
        if counted:
            verified.append(process_key)
        runs = len(verified)
        if runs >= 2:
            persistence_status = PersistenceStatus.STABLE
        elif runs == 1:
            persistence_status = PersistenceStatus.VERIFYING
        else:
            persistence_status = PersistenceStatus.CANDIDATE
        updated = replace(
            definition,
            bindings=resolved_bindings,
            process_id=status.process_id,
            process_created_at=status.process_created_at,
            executable_path=(
                str(status.executable_path.resolve()) if status.executable_path else ""
            ),
            executable_sha256=status.executable_sha256 or definition.executable_sha256,
            persistence_status=persistence_status,
            verified_processes=tuple(verified),
            last_error="",
        )
        self._modifiers.save(updated)
        if runs >= 2:
            message = "验证成功，这个修改器现在可以在游戏重启后自动恢复。"
        elif runs == 1:
            message = "已通过第 1 次重启验证。再重启游戏验证一次，就能长期自动恢复。"
        elif counted is False and definition.origin_process_key:
            message = "当前数值与定位结果一致；这次游戏启动不重复计入重启验证次数。"
        else:
            message = "当前数值与定位结果一致，但这次启动不满足独立重启验证条件。"
        return ModifierValidationResult(
            success=True,
            message=message,
            modifier=updated,
        )

    def remember_lesson(
        self,
        task: str,
        scope: str,
        method_kind: str,
        steps: str,
        why_success: str,
        tags: str = "",
    ) -> ExperienceRecord:
        """保存 AI 总结的通用方法或游戏特例，返回经验记录。"""
        normalized_task = task.strip()
        normalized_reason = why_success.strip()
        step_items = tuple(
            line.strip()
            for line in steps.splitlines()
            if line.strip()
        )
        if not normalized_task or not normalized_reason or not step_items:
            raise ValueError("任务、成功原因和步骤不能为空")
        try:
            method_scope = MethodScope(scope.strip().lower())
        except ValueError:
            raise ValueError("scope 只支持 general 或 game") from None
        try:
            kind = MethodKind(method_kind.strip().lower())
        except ValueError:
            raise ValueError("method_kind 不是支持的方法类型") from None
        tag_items = tuple(
            item.strip()
            for item in tags.replace("，", ",").split(",")
            if item.strip()
        )
        general = method_scope is MethodScope.GENERAL
        record = ExperienceRecord(
            game_key="*" if general else self._game_key(),
            game_name="通用方法" if general else self.workspace.name,
            task=normalized_task,
            executable_sha256="" if general else self._current_digest(),
            method_kind=kind,
            scope=method_scope,
            steps=step_items,
            why_success=normalized_reason,
            tags=tag_items,
        )
        self._experiences.save(record)
        return record

    def recall_lessons(
        self,
        query: str = "",
        include_general: bool = True,
        limit: int = 8,
    ) -> list[ExperienceRecord]:
        """检索当前游戏特例和通用方法，返回经验列表。"""
        records = self._experiences.search(
            game_key=self._game_key(),
            query=query,
            include_general=include_general,
            limit=50,
        )
        if not records:
            return []
        digest = self._current_digest()
        records = [
            item for item in records
            if "写入用户数值后逐个读回验证" not in item.steps
            and (not item.executable_sha256 or not digest or item.executable_sha256.casefold() == digest)
        ]
        trials = [item for item in records if item.trial_key and item.source == "user_confirmed"]
        if trials:
            successes = Counter((item.executable_sha256, item.trial_key) for item in trials)
            failures = Counter(
                (item.executable_sha256, item.trial_key)
                for item in self._failures.search(self._game_key(), "", 20)
                if item.source == "user_confirmed" and item.trial_key
            ) if self._failures else Counter()
            modifiers = {item.id: item.validation_runs for item in self.list_modifiers()}
            records = [
                replace(
                    item,
                    recent_successes=successes[item.executable_sha256, item.trial_key],
                    recent_failures=failures[item.executable_sha256, item.trial_key],
                    restart_checks=min(2, max(item.restart_checks, modifiers.get(item.modifier_id, 0))),
                ) if item.trial_key else item
                for item in records
            ]
        records.sort(key=lambda item: (
            item.recent_failures < max(2, item.recent_successes),
            item.scope is MethodScope.GAME,
            bool(digest and item.executable_sha256),
            item.source in ("user_confirmed", "verified"),
            item.restart_checks,
            item.created_at.timestamp(),
        ), reverse=True)
        return records[:max(1, min(50, limit))]

    def _current_digest(self) -> str:
        if self._identity is not None:
            try:
                return self._identity.inspect(self.workspace).executable_sha256.casefold()
            except (OSError, RuntimeError, ValueError):
                return ""
        return self._profile.executable_sha256.casefold() if self._profile else ""

    def remember_preference(self, text: str) -> UserPreference:
        """保存一条用户长期偏好，返回保存后的记录。"""
        if self._preferences is None:
            raise ToolError(
                ToolStatus.UNSUPPORTED,
                "当前没有可用的用户偏好存储",
                "请按玩家这次的要求直接处理，不要声称已经记住",
            )
        try:
            return self._preferences.add(text)
        except OSError as error:
            raise ToolError(
                ToolStatus.WRITE_FAILED,
                f"偏好写入失败：{error}",
                "告诉玩家这次没有记住，但不影响当前操作",
            ) from error

    def list_preferences(self) -> list[UserPreference]:
        """读取全部用户偏好，返回按创建时间正序的列表。"""
        if self._preferences is None:
            return []
        return self._preferences.load()

    def build_memory_context(self, user_input: str) -> str:
        """按本轮目标带出偏好、相关经验和失败记录，返回要拼进系统提示的文本。"""
        sections = [
            section
            for section in (
                self._context_preferences(),
                self._context_lessons(user_input),
                self._context_failures(user_input),
            )
            if section
        ]
        if not sections:
            return ""
        return (
            "## 本轮自动带出的历史记录\n"
            "以下是程序按玩家这句话检索到的既有记录，只作参考。"
            "它们不代表本轮已经完成任何步骤，涉及数值、地址和文件都必须重新验证。\n\n"
            + "\n\n".join(sections)
        )

    def _context_preferences(self) -> str:
        """把用户长期偏好整理成系统提示段落，没有偏好时返回空字符串。"""
        try:
            records = self.list_preferences()
        except (ValueError, RuntimeError, OSError):
            return ""
        if not records:
            return ""
        lines = ["### 玩家的长期偏好（每次对话都适用）"]
        for item in records[-MEMORY_CONTEXT_PREFERENCE_LIMIT:]:
            lines.append(f"- {item.normalized_text()[:MEMORY_CONTEXT_PREFERENCE_CHARS]}")
        return "\n".join(lines)

    def _context_lessons(self, user_input: str) -> str:
        """按本轮输入匹配成功经验，返回精简段落；没有命中时返回空字符串。

        宁可什么都不带，也不要因为没命中就退回最近几条：无关经验会被模型
        当成适用方法直接照做，比空着危险得多。需要更多线索时由模型自己
        调用 recall_modification_lessons 检索。
        """
        try:
            candidates = self.recall_lessons("", True, 50)
        except (ValueError, RuntimeError, OSError):
            return ""
        if not candidates:
            return ""
        keywords = _extract_context_keywords(user_input)
        records = [
            item for item in candidates if _matches_context_keywords(item, keywords)
        ][:MEMORY_CONTEXT_EXPERIENCE_LIMIT]
        if not records:
            return ""
        lines = ["### 相关成功经验"]
        for record in records:
            scope = "通用" if record.scope is MethodScope.GENERAL else record.game_name
            lines.append(f"- [{scope} · {record.verification_label}] {record.task}")
            lines.append(
                f"  为什么有效：{record.why_success[:MEMORY_CONTEXT_REASON_CHARS]}"
            )
            for index, step in enumerate(
                record.steps[:MEMORY_CONTEXT_STEP_LIMIT], start=1
            ):
                text = step[:MEMORY_CONTEXT_STEP_CHARS]
                prefix = "" if STEP_NUMBER_PATTERN.match(text) else f"{index}. "
                lines.append(f"  {prefix}{text}")
        return "\n".join(lines)

    def _context_failures(self, user_input: str) -> str:
        """读取与本轮目标相关的失败记录，返回精简段落。

        同款游戏的失败记录一律带出；同引擎但不同游戏的，只有描述里出现
        本轮关键词时才带出，避免把别人的坑当成自己的结论。
        """
        try:
            records = self.recall_failures(MEMORY_CONTEXT_FAILURE_LIMIT * 3)
        except (ValueError, RuntimeError, OSError):
            return ""
        if not records:
            return ""
        keywords = _extract_context_keywords(user_input)
        game_key = self._game_key()
        relevant = [
            record
            for record in records
            if record.game_key == game_key
            or _matches_failure_keywords(record, keywords)
        ][:MEMORY_CONTEXT_FAILURE_LIMIT]
        if not relevant:
            return ""
        lines = ["### 已经失败过的做法（不要重复）"]
        for record in relevant:
            lines.append(
                f"- {record.game_name}（{record.engine or '未知引擎'}）："
                f"{record.cause_label}。{record.summary[:MEMORY_CONTEXT_SUMMARY_CHARS]}"
            )
        return "\n".join(lines)

    def remember_failure(
        self,
        cause: str,
        summary: str,
        attempted: str = "",
    ) -> FailureRecord:
        """记录一次放弃尝试的原因和已试方案，返回失败记录。"""
        if self._failures is None:
            raise ToolError(
                ToolStatus.UNSUPPORTED,
                "当前没有可用的失败记忆存储",
                "请直接告诉玩家这次没有做成，并说明原因",
            )
        try:
            parsed_cause = FailureCause(cause.strip().casefold())
        except ValueError:
            options = "、".join(item.value for item in FailureCause)
            raise ToolError(
                ToolStatus.INVALID_INPUT,
                f"cause 只支持：{options}",
                "请从上面选一个最接近的原因",
            ) from None
        text = summary.strip()
        if not text:
            raise ToolError(
                ToolStatus.INVALID_INPUT,
                "失败说明不能为空",
                "请用一句话写清为什么这次放弃",
            )
        profile = self.game_profile()
        record = FailureRecord(
            game_key=self._game_key(),
            game_name=self.workspace.name,
            engine=profile.engine,
            cause=parsed_cause,
            summary=text[:300],
            attempted=tuple(
                line.strip() for line in attempted.splitlines() if line.strip()
            ),
            support_verdict=profile.support.verdict.value,
            executable_sha256=profile.executable_sha256,
        )
        self._failures.save(record)
        return record

    def recall_failures(self, limit: int = 4) -> list[FailureRecord]:
        """检索同款游戏和同引擎的失败记录，返回列表。"""
        if self._failures is None:
            return []
        engine = ""
        if self._profile is not None:
            engine = self._profile.engine
        elif self._identity is not None:
            try:
                engine = self._identity.inspect(self.workspace).engine
            except (OSError, RuntimeError, ValueError):
                engine = ""
        digest = self._current_digest()
        return [
            item for item in self._failures.search(self._game_key(), engine, limit)
            if item.game_key != self._game_key() or not digest or not item.executable_sha256
            or item.executable_sha256.casefold() == digest
        ]

    def _game_key(self) -> str:
        """生成按游戏目录区分的稳定经验键，返回字符串。"""
        return str(self.workspace.directory.resolve()).casefold()

    def _record_success(
        self,
        definition: ModifierDefinition,
        intent: str,
    ) -> None:
        """把一次成功修改的步骤和原因写入经验库，完成后返回空。"""
        address_count = sum(len(binding.addresses) for binding in definition.bindings)
        memory_types = "、".join(
            sorted({binding.memory_type.value for binding in definition.bindings})
        )
        record = ExperienceRecord(
            game_key=self._game_key(),
            game_name=self.workspace.name,
            task=intent.strip() or definition.name,
            method_kind=MethodKind.MEMORY_SCAN,
            scope=MethodScope.GAME,
            steps=(
                f"定位并确认游戏进程 {definition.process_id} 正在运行",
                f"扫描数值类型 {memory_types}，筛选到 {address_count} 个候选地址",
                f"生成修改器“{definition.name}”并绑定这些地址",
                "写入用户数值并由玩家检查实际游戏行为",
            ),
            why_success="筛选到单个候选，写入后由玩家确认游戏内实际生效",
            tags=("内存扫描", memory_types),
            evidence="玩家从修改器面板确认游戏内效果",
            modifier_id=definition.id,
            trial_key=_trial_key(definition),
            executable_sha256=definition.executable_sha256,
            restart_checks=min(2, definition.validation_runs),
            source="user_confirmed",
        )
        self._experiences.save(record)

    def _get_session(self, session_id: str) -> ScanSession:
        """读取属于当前游戏的扫描会话，返回会话或抛出异常。"""
        session = self._scan_sessions.get(session_id)
        if session is None or session.workspace_id != self.workspace.id:
            raise ToolError(
                ToolStatus.STALE_CONTEXT,
                "找不到这次扫描，扫描会话已经失效",
                "请重新确认游戏画面当前值，并重新开始一次扫描",
            )
        return session

    def _require_session_process(
        self,
        session: ScanSession,
        status: GameRuntimeStatus,
    ) -> None:
        """确认扫描仍属于当前游戏启动实例，不属于时抛出异常。"""
        if status.process_id != session.process_id:
            raise ToolError(
                ToolStatus.STALE_CONTEXT,
                "游戏进程已经变化，旧的扫描结果不再属于当前对局",
                "请重新确认游戏画面当前值，并重新开始一次扫描",
            )
        if (
            session.process_created_at is not None
            and (
                status.process_created_at is None
                or abs(status.process_created_at - session.process_created_at) > 0.01
            )
        ):
            raise ToolError(
                ToolStatus.STALE_CONTEXT,
                "游戏进程号已被其他进程复用，旧扫描结果作废",
                "请重新确认游戏画面当前值，并重新开始一次扫描",
            )

    def _build_locator_candidates(
        self,
        status: GameRuntimeStatus,
        memory_type: MemoryValueType,
        addresses: tuple[int, ...],
        field_key: str = "",
        field_label: str = "",
    ) -> tuple[LocatorCandidate, ...]:
        """为每个扫描地址生成定位规则，生成失败时保留空规则。"""
        if self._locators is None or status.process_id is None:
            return ()
        executable_name = (
            status.executable_path.name if status.executable_path is not None else ""
        )
        game_builder = getattr(self._locators, "build_game_locator", None)
        chain_builder = getattr(self._locators, "build_pointer_chains", None)
        chain_scanned = 0
        candidates: list[LocatorCandidate] = []
        for address in addresses:
            try:
                locators = self._locators.build_locators(
                    status.process_id,
                    address,
                    memory_type,
                )
            except (OSError, RuntimeError, ValueError):
                locators = ()
            if callable(game_builder) and executable_name:
                try:
                    game_locators = game_builder(
                        status.process_id,
                        address,
                        memory_type,
                        executable_name,
                        field_key,
                        field_label,
                        status.executable_sha256 or "",
                    )
                except (OSError, RuntimeError, ValueError):
                    game_locators = ()
                locators = tuple(game_locators) + tuple(locators)
            # 指针链比 AOB 更耐重启，只要目标不在模块内就优先搜链，
            # 解析时按顺序取第一个成功的规则，因此把链放在前面。
            inside_module = any(
                isinstance(item, ModuleOffsetLocator) for item in locators
            )
            if (
                not inside_module
                and callable(chain_builder)
                and chain_scanned < MAX_POINTER_SCAN_ADDRESSES
            ):
                chain_scanned += 1
                try:
                    chains = chain_builder(
                        status.process_id,
                        address,
                        pointer_size_for(status),
                    )
                except (OSError, RuntimeError, ValueError):
                    chains = ()
                if chains:
                    locators = tuple(chains) + tuple(locators)
            candidates.append(LocatorCandidate(address=address, locators=locators))
        return tuple(candidates)

    def _ensure_game_locators(
        self,
        definition: ModifierDefinition,
        status: GameRuntimeStatus,
    ) -> ModifierDefinition:
        """为旧修改器补上已支持游戏的语义定位器，返回更新后的定义。"""
        if self._locators is None or status.process_id is None:
            return definition
        executable_name = (
            status.executable_path.name if status.executable_path is not None else ""
        )
        game_builder = getattr(self._locators, "build_game_locator", None)
        if not executable_name or not callable(game_builder):
            return definition
        field_map = {field.key: field for field in definition.fields}
        changed = False
        bindings: list[ModifierBinding] = []
        for binding in definition.bindings:
            if len(binding.candidates) != 1 or any(
                locator.kind.value == "lua_table"
                for locator in binding.candidates[0].locators
            ):
                bindings.append(binding)
                continue
            field = field_map.get(binding.field_key)
            if field is None:
                bindings.append(binding)
                continue
            try:
                extra = game_builder(
                    status.process_id,
                    binding.candidates[0].address,
                    binding.memory_type,
                    executable_name,
                    field.key,
                    field.label,
                    status.executable_sha256 or "",
                    require_address_match=False,
                )
            except (OSError, RuntimeError, ValueError):
                extra = ()
            if not extra:
                bindings.append(binding)
                continue
            candidate = replace(
                binding.candidates[0],
                locators=tuple(extra) + binding.candidates[0].locators,
            )
            bindings.append(replace(binding, candidates=(candidate,)))
            changed = True
        return replace(definition, bindings=tuple(bindings)) if changed else definition

    def _resolve_binding(self, process_id: int, binding: ModifierBinding) -> ModifierBinding:
        """解析一个字段的全部候选，返回替换为当前地址的绑定。"""
        if not binding.candidates:
            raise ToolError(
                ToolStatus.UNSUPPORTED,
                "这个修改器只记录了本次进程的地址，没有可用于重启后恢复的定位规则",
                "请重新制作一次修改器，让程序保存定位规则",
            )
        if self._locators is None:
            raise ToolError(
                ToolStatus.UNSUPPORTED,
                "当前运行环境没有可用的持久化定位能力",
                "请告知玩家这次只能在本局使用，重启后需要重新制作",
            )
        addresses: list[int] = []
        last_error = ""
        for candidate in binding.candidates:
            resolved: int | None = None
            for locator in candidate.locators:
                try:
                    resolved = self._locators.resolve(process_id, locator)
                    break
                except (OSError, RuntimeError, ValueError) as error:
                    last_error = str(error)
            if resolved is None:
                friendly_error = last_error or "定位规则不可用"
                if "特征" in friendly_error or "AOB" in friendly_error.upper():
                    friendly_error = "游戏重启后旧定位已经失效，需要按当前值重新定位"
                raise ToolError(
                    ToolStatus.NEED_OBSERVATION,
                    f"这次没有找到原来的数据位置：{friendly_error}",
                    "请让玩家提供游戏画面上的当前值，按当前值重新扫描后再定位",
                )
            addresses.append(resolved)
        return replace(binding, addresses=tuple(addresses))

    def _normalize_current_values(
        self,
        definition: ModifierDefinition,
        values: Mapping[str, ModifierScalar],
    ) -> dict[str, ModifierScalar]:
        """把字段名称别名和数字字符串规范为字段标识，返回新字典。"""
        key_map = {field.key: field for field in definition.fields}
        label_counts: dict[str, int] = {}
        for field in definition.fields:
            label_counts[field.label] = label_counts.get(field.label, 0) + 1
        normalized: dict[str, ModifierScalar] = {}
        for raw_key, raw_value in values.items():
            key = str(raw_key).strip()
            if key in key_map:
                field = key_map[key]
            elif label_counts.get(key) == 1:
                field = next(item for item in definition.fields if item.label == key)
            else:
                raise ValueError(f"未知字段：{key}，请使用修改器显示的字段名称")
            value = raw_value
            if isinstance(value, str):
                text = value.strip()
                if field.value_type is ModifierValueType.INTEGER:
                    try:
                        value = int(text, 10)
                    except ValueError:
                        raise ValueError(f"{field.label}必须是整数") from None
                elif field.value_type is ModifierValueType.FLOAT:
                    try:
                        value = float(text)
                    except ValueError:
                        raise ValueError(f"{field.label}必须是数字") from None
                elif field.value_type is ModifierValueType.BOOLEAN:
                    if text in {"是", "true", "1"}:
                        value = True
                    elif text in {"否", "false", "0"}:
                        value = False
                    else:
                        raise ValueError(f"{field.label}只能填写“是”或“否”")
            normalized[field.key] = value
        return normalized

    def _values_equal(
        self,
        memory_type: MemoryValueType,
        left: int | float,
        right: int | float,
    ) -> bool:
        """比较内存读回值和用户当前值，返回是否一致。"""
        if memory_type in (MemoryValueType.FLOAT, MemoryValueType.DOUBLE):
            tolerance = max(1e-6, abs(float(right)) * 1e-5)
            return math.isclose(
                float(left),
                float(right),
                rel_tol=1e-5,
                abs_tol=tolerance,
            )
        return int(left) == int(right)

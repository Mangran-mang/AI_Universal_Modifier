"""为单个游戏会话组装工具、诊断、经验库和游戏修改服务。"""

from dataclasses import dataclass
from pathlib import Path

from langchain_core.tools import BaseTool

from universal_modifier.application.services.diagnostic_service import DiagnosticService
from universal_modifier.application.services.analysis_service import AnalysisService
from universal_modifier.application.services.experience_pack_service import ExperiencePackService
from universal_modifier.application.services.web_search_service import WebSearchService
from universal_modifier.infrastructure.game.analysis.unitypy_backend import UnityPyBackend
from universal_modifier.infrastructure.search.bing import BingSearch
from universal_modifier.infrastructure.search.composite import CompositeSearch
from universal_modifier.infrastructure.search.duckduckgo import DuckDuckGoSearch
from universal_modifier.application.services.file_modifier_service import (
    FileModifierService,
)
from universal_modifier.application.services.game_adapter_registry import (
    GameAdapterRegistry,
)
from universal_modifier.application.services.game_tool_service import GameToolService
from universal_modifier.application.services.tool_budget import ToolBudget
from universal_modifier.infrastructure.persistence.audit.jsonl_write_audit import JsonlWriteAuditLog
from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.infrastructure.config.paths import data_directory
from universal_modifier.infrastructure.persistence.modifiers.json_modifier_repository import JsonModifierRepository
from universal_modifier.infrastructure.persistence.sessions.scan_sessions import JsonScanSessionRepository
from universal_modifier.infrastructure.persistence.experiences.experience_pack_store import JsonExperiencePackStore
from universal_modifier.infrastructure.persistence.experiences.experience_repository import JsonlExperienceRepository
from universal_modifier.infrastructure.persistence.experiences.failure_memory import JsonlFailureMemoryRepository
from universal_modifier.infrastructure.persistence.preferences.json_user_preference import JsonUserPreferenceRepository
from universal_modifier.infrastructure.agent.tools.game_tools import create_game_tools
from universal_modifier.infrastructure.game.diagnostics.game_support import DirectoryGameSupportInspector
from universal_modifier.infrastructure.game.diagnostics.save_locator import UserDataSaveLocator
from universal_modifier.infrastructure.game.diagnostics.readonly_commands import ReadOnlyDiagnosticRunner
from universal_modifier.infrastructure.game.memory.memory_engine import MemoryModificationEngine
from universal_modifier.infrastructure.game.memory.windows_memory import WindowsProcessMemory
from universal_modifier.infrastructure.game.locator.address_locator import WindowsAddressLocator
from universal_modifier.infrastructure.game.locator.balatro_adapter import BalatroGameAdapter
from universal_modifier.infrastructure.game.locator.balatro_lua import BalatroLuaAdapter
from universal_modifier.infrastructure.game.locator.game_identity_inspector import GameIdentityInspector
from universal_modifier.infrastructure.game.locator.game_runtime import PsutilGameRuntime
from universal_modifier.infrastructure.game.locator.module_inspector import WindowsModuleInspector


@dataclass(frozen=True, slots=True)
class GameToolkit:
    """保存一个游戏会话的服务、诊断、工具列表和调用预算。"""

    service: GameToolService
    diagnostics: DiagnosticService
    packs: ExperiencePackService
    tools: list[BaseTool]
    budget: ToolBudget


def project_data_directory() -> Path:
    """定位项目本地数据目录，并返回绝对路径。"""
    return data_directory()


def build_adapter_registry(memory: WindowsProcessMemory) -> GameAdapterRegistry:
    """登记全部内置游戏适配器，返回注册表；新增适配器只改这一处。"""
    return GameAdapterRegistry(
        adapters=[BalatroGameAdapter(BalatroLuaAdapter(memory))]
    )


def build_game_toolkit(
    workspace: GameWorkspace,
    data_directory: Path | None = None,
) -> GameToolkit:
    """为指定游戏创建完整工具链，返回工具集。"""
    data_root = data_directory or project_data_directory()
    runtime = PsutilGameRuntime()
    memory = WindowsProcessMemory()
    scan_sessions = JsonScanSessionRepository(data_root / "扫描会话")
    modifiers = JsonModifierRepository(data_root / "修改器", workspace)
    locators = WindowsAddressLocator(
        memory,
        WindowsModuleInspector(),
        adapters=build_adapter_registry(memory),
    )
    experiences = JsonlExperienceRepository.for_game(data_root, workspace.directory)
    packs = ExperiencePackService(
        workspace=workspace,
        identity_provider=GameIdentityInspector(),
        store=JsonExperiencePackStore(data_root / "经验包"),
        local_experiences=experiences,
    )
    diagnostics = DiagnosticService(
        workspace,
        ReadOnlyDiagnosticRunner(data_root / "日志" / "诊断审计.jsonl"),
    )
    audit = JsonlWriteAuditLog(data_root / "日志" / "写入审计.jsonl")
    engine = MemoryModificationEngine(runtime, memory, locators, audit)
    files = FileModifierService(workspace, data_root / "备份", audit)
    service = GameToolService(
        workspace=workspace,
        runtime=runtime,
        memory=memory,
        scan_sessions=scan_sessions,
        modifiers=modifiers,
        engine=engine,
        experiences=experiences,
        locators=locators,
        files=files,
        support=DirectoryGameSupportInspector(),
        saves=UserDataSaveLocator(),
        identity=GameIdentityInspector(),
        failures=JsonlFailureMemoryRepository(data_root),
        preferences=JsonUserPreferenceRepository(data_root),
        data_directory=data_root,
        analysis=AnalysisService((UnityPyBackend(),)),
        search=WebSearchService(
            CompositeSearch((BingSearch(), DuckDuckGoSearch()))
        ),
    )
    budget = ToolBudget()
    return GameToolkit(
        service=service,
        diagnostics=diagnostics,
        packs=packs,
        tools=create_game_tools(service, diagnostics, packs, budget),
        budget=budget,
    )


def build_modifier_service(
    workspace: GameWorkspace,
    data_directory: Path | None = None,
) -> GameToolService:
    """为会话恢复单独装配修改器服务，返回可读取持久存档的服务。"""
    return build_game_toolkit(workspace, data_directory).service

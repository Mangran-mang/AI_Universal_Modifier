"""为单个游戏会话组装工具、诊断、经验库和游戏修改服务。"""

from dataclasses import dataclass
from pathlib import Path

from langchain_core.tools import BaseTool

from 万能修改器.应用.服务.diagnostic_service import DiagnosticService
from 万能修改器.应用.服务.experience_pack_service import ExperiencePackService
from 万能修改器.应用.服务.game_tool_service import GameToolService
from 万能修改器.领域.模型.workspace import GameWorkspace
from 万能修改器.基础设施.持久化.文本修改器.json_modifier_repository import JsonModifierRepository
from 万能修改器.基础设施.持久化.内存仓库.scan_sessions import InMemoryScanSessionRepository
from 万能修改器.基础设施.持久化.文本经验库.experience_pack_store import JsonExperiencePackStore
from 万能修改器.基础设施.持久化.文本经验库.experience_repository import JsonlExperienceRepository
from 万能修改器.基础设施.智能体框架.工具.game_tools import create_game_tools
from 万能修改器.基础设施.游戏.诊断.readonly_commands import ReadOnlyDiagnosticRunner
from 万能修改器.基础设施.游戏.内存.memory_engine import MemoryModificationEngine
from 万能修改器.基础设施.游戏.内存.windows_memory import WindowsProcessMemory
from 万能修改器.基础设施.游戏.定位.address_locator import WindowsAddressLocator
from 万能修改器.基础设施.游戏.定位.game_identity_inspector import GameIdentityInspector
from 万能修改器.基础设施.游戏.定位.game_runtime import PsutilGameRuntime
from 万能修改器.基础设施.游戏.定位.module_inspector import WindowsModuleInspector


@dataclass(frozen=True, slots=True)
class GameToolkit:
    """保存一个游戏会话的服务、诊断和 LangChain 工具列表。"""

    service: GameToolService
    diagnostics: DiagnosticService
    packs: ExperiencePackService
    tools: list[BaseTool]


def project_data_directory() -> Path:
    """定位项目本地数据目录，并返回绝对路径。"""
    return Path(__file__).resolve().parents[3] / "本地数据"


def build_game_toolkit(
    workspace: GameWorkspace,
    data_directory: Path | None = None,
) -> GameToolkit:
    """为指定游戏创建完整工具链，返回工具集。"""
    data_root = data_directory or project_data_directory()
    runtime = PsutilGameRuntime()
    memory = WindowsProcessMemory()
    scan_sessions = InMemoryScanSessionRepository()
    modifiers = JsonModifierRepository(data_root / "修改器", workspace)
    locators = WindowsAddressLocator(memory, WindowsModuleInspector())
    experiences = JsonlExperienceRepository(data_root)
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
    engine = MemoryModificationEngine(runtime, memory, locators)
    service = GameToolService(
        workspace=workspace,
        runtime=runtime,
        memory=memory,
        scan_sessions=scan_sessions,
        modifiers=modifiers,
        engine=engine,
        experiences=experiences,
        locators=locators,
    )
    return GameToolkit(
        service=service,
        diagnostics=diagnostics,
        packs=packs,
        tools=create_game_tools(service, diagnostics, packs),
    )


def build_modifier_service(
    workspace: GameWorkspace,
    data_directory: Path | None = None,
) -> GameToolService:
    """为会话恢复单独装配修改器服务，返回可读取持久存档的服务。"""
    return build_game_toolkit(workspace, data_directory).service

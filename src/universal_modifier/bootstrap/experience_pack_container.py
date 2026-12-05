"""组装某个游戏的经验包管理服务。"""

from pathlib import Path

from universal_modifier.application.services.experience_pack_service import ExperiencePackService
from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.infrastructure.config.paths import data_directory
from universal_modifier.infrastructure.persistence.experiences.experience_pack_store import JsonExperiencePackStore
from universal_modifier.infrastructure.persistence.experiences.experience_repository import JsonlExperienceRepository
from universal_modifier.infrastructure.game.locator.game_identity_inspector import GameIdentityInspector


def default_data_directory() -> Path:
    """计算默认本地数据目录，返回绝对路径。"""
    return data_directory()


def build_experience_pack_service(
    workspace: GameWorkspace,
    data_directory: Path | None = None,
) -> ExperiencePackService:
    """为指定游戏创建经验包服务，返回服务对象。"""
    data_root = data_directory or default_data_directory()
    return ExperiencePackService(
        workspace=workspace,
        identity_provider=GameIdentityInspector(),
        store=JsonExperiencePackStore(data_root / "经验包"),
        local_experiences=JsonlExperienceRepository.for_game(data_root, workspace.directory),
    )

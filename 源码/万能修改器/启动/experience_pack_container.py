"""组装某个游戏的经验包管理服务。"""

from pathlib import Path

from 万能修改器.应用.服务.experience_pack_service import ExperiencePackService
from 万能修改器.领域.模型.workspace import GameWorkspace
from 万能修改器.基础设施.持久化.文本经验库.experience_pack_store import JsonExperiencePackStore
from 万能修改器.基础设施.持久化.文本经验库.experience_repository import JsonlExperienceRepository
from 万能修改器.基础设施.游戏.定位.game_identity_inspector import GameIdentityInspector


def default_data_directory() -> Path:
    """计算默认本地数据目录，返回绝对路径。"""
    return Path(__file__).resolve().parents[3] / "本地数据"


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
        local_experiences=JsonlExperienceRepository(data_root),
    )

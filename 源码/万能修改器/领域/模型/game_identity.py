"""不包含本机路径的可移植游戏身份模型。"""

import re
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class GameIdentity:
    """保存用于经验包匹配的游戏名称、可执行文件指纹和引擎类型。"""

    name: str
    executable_name: str
    executable_size: int
    executable_sha256: str
    engine: str


def portable_game_folder_name(identity: GameIdentity) -> str:
    """生成适合经验包目录的可移植游戏文件夹名，返回安全名称。"""
    safe_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", identity.name).strip(" .")
    safe_name = (safe_name or "未命名游戏")[:40]
    return f"{safe_name}__{identity.executable_sha256[:8]}"

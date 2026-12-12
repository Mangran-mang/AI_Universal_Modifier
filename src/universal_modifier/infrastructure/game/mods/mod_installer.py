"""把模组包安全地装进游戏的模组目录。

只做文件层面的操作：校验归属、原子写入、更新与卸载。
具体生成什么脚本由调用方决定，不同游戏只是不同的模组包。
"""

import json
import os
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from universal_modifier.domain.models.game_mod import GameModPackage

MANIFEST_NAME = "manifest.json"
OWNER_KEY = "aium_owner"


class ModInstaller:
    """负责模组目录内的安装、更新与卸载。"""

    def __init__(self, manifest_name: str = MANIFEST_NAME) -> None:
        """设置清单文件名，初始化后返回空。"""
        self._manifest_name = manifest_name

    def install(self, package: GameModPackage, mods_directory: Path) -> Path:
        """安装或更新模组，返回模组目录。"""
        package.validate()
        mods_directory = mods_directory.resolve()
        mods_directory.mkdir(parents=True, exist_ok=True)
        destination = (mods_directory / package.folder).resolve()
        if mods_directory not in destination.parents:
            raise ValueError("模组目录超出了游戏模组文件夹，已拒绝写入")

        if destination.exists():
            if not self._owned_by_us(destination, package.owner):
                raise ValueError(
                    f"模组目录里已有同名内容但不属于本工具：{package.folder}"
                )
            self._rewrite(destination, package)
            return destination

        with TemporaryDirectory(dir=mods_directory.parent) as temporary:
            staging = Path(temporary) / package.folder
            self._rewrite(staging, package, create=True)
            os.replace(staging, destination)
        return destination

    def uninstall(self, package: GameModPackage, mods_directory: Path) -> bool:
        """卸载本工具安装的模组，返回是否真的删除了内容。"""
        package.validate()
        root = mods_directory.resolve()
        destination = (root / package.folder).resolve()
        if destination.parent != root or destination != root / package.folder:
            raise ValueError("模组目录不匹配，未删除")
        if not destination.is_dir():
            return False
        if not self._owned_by_us(destination, package.owner):
            raise ValueError("这个模组目录不属于本工具，未删除")
        shutil.rmtree(destination, ignore_errors=False)
        return True

    def is_installed(self, package: GameModPackage, mods_directory: Path) -> bool:
        """判断模组是否已安装且属于本工具，返回布尔值。"""
        destination = (mods_directory.resolve() / package.folder).resolve()
        return destination.is_dir() and self._owned_by_us(
            destination, package.owner
        )

    def _rewrite(
        self,
        destination: Path,
        package: GameModPackage,
        create: bool = False,
    ) -> None:
        """把模组文件写入目标目录，单个文件原子替换。"""
        if create:
            destination.mkdir(parents=True, exist_ok=True)
        for relative, content in package.files:
            target = (destination / relative.replace("\\", "/")).resolve()
            if destination not in target.parents:
                raise ValueError(f"模组文件路径超出了模组目录：{relative}")
            target.parent.mkdir(parents=True, exist_ok=True)
            staged = target.with_name(target.name + ".aium.tmp")
            try:
                staged.write_text(content, encoding="utf-8")
                os.replace(staged, target)
            finally:
                staged.unlink(missing_ok=True)
        manifest = {
            "name": package.display_name,
            "description": package.description,
            OWNER_KEY: package.owner,
        }
        (destination / self._manifest_name).write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _owned_by_us(self, destination: Path, owner: str) -> bool:
        """读取清单确认模组归属，返回布尔值。"""
        path = destination / self._manifest_name
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return False
        if not isinstance(data, dict):
            return False
        return data.get(OWNER_KEY) == owner

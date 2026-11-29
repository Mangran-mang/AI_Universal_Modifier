"""经验包的保存、脱敏、校验和启用测试。"""

import json
import shutil
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from universal_modifier.application.services.experience_pack_service import ExperiencePackService
from universal_modifier.domain.models.experience import ExperienceRecord, MethodKind, MethodScope
from universal_modifier.domain.models.experience_pack import ExperiencePack, SharedLesson
from universal_modifier.domain.models.game_identity import GameIdentity, portable_game_folder_name
from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.infrastructure.persistence.experiences.experience_pack_store import JsonExperiencePackStore
from universal_modifier.infrastructure.persistence.experiences.experience_repository import JsonlExperienceRepository
from universal_modifier.infrastructure.agent.tools.game_tools import format_experiences


def make_identity() -> GameIdentity:
    """构造固定测试游戏身份，返回游戏身份。"""
    return GameIdentity(
        name="星露谷物语",
        executable_name="星露谷物语.exe",
        executable_size=1024,
        executable_sha256="a" * 64,
        engine="Unity",
    )


class FixedIdentityProvider:
    """返回固定测试身份的探测适配器。"""

    def inspect(self, workspace: GameWorkspace) -> GameIdentity:
        """返回固定游戏身份。"""
        return make_identity()


class ExperiencePackStoreTest(unittest.TestCase):
    """验证包文件、可读说明和启用状态。"""

    def test_saves_pack_markdown_and_persists_enabled_state(self) -> None:
        """检查经验包可读文件与启用状态持久化，并返回空。"""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = JsonExperiencePackStore(root / "经验包")
            pack = ExperiencePack(
                game=make_identity(),
                author="测试作者",
                name="星露谷金币经验",
                lessons=(
                    SharedLesson(
                        task="修改金币",
                        method_kind=MethodKind.MEMORY_SCAN,
                        steps=("扫描 int32", "筛选候选", "写入验证"),
                        why_success="金币使用 int32 且地址可收敛",
                        tags=("金币",),
                    ),
                ),
            )
            path = store.save(pack)
            self.assertTrue(path.exists())
            self.assertTrue(path.with_suffix(".md").exists())
            self.assertTrue((path.parent / "游戏信息.json").exists())
            self.assertTrue(path.parent.name.startswith("星露谷物语__"))

            loaded = store.list_for_game(make_identity())[0]
            self.assertFalse(loaded.enabled)
            store.set_enabled(pack.pack_id, loaded.pack.checksum, True)
            reloaded = JsonExperiencePackStore(root / "经验包")
            self.assertTrue(reloaded.list_for_game(make_identity())[0].enabled)

    def test_imports_pack_into_matching_game_folder(self) -> None:
        """检查外部经验包被校验并归档到游戏目录，并返回空。"""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_store = JsonExperiencePackStore(root / "来源")
            source_path = source_store.save(
                ExperiencePack(
                    game=make_identity(),
                    author="分享者",
                    name="可导入经验",
                    lessons=(
                        SharedLesson(
                            task="修改金币",
                            method_kind=MethodKind.MEMORY_SCAN,
                            steps=("扫描", "筛选"),
                            why_success="读回一致",
                        ),
                    ),
                )
            )
            target_store = JsonExperiencePackStore(root / "目标")
            imported = target_store.import_pack_file(source_path, make_identity())
            self.assertTrue(imported.exists())
            self.assertTrue(imported.parent.name.startswith("星露谷物语__"))
            loaded = target_store.list_for_game(make_identity())
            self.assertEqual(len(loaded), 1)
            self.assertFalse(loaded[0].enabled)

    def test_pack_for_another_game_version_is_rejected(self) -> None:
        """检查不同游戏版本的经验包不会被加载，并返回空。"""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = JsonExperiencePackStore(root)
            path = store.save(
                ExperiencePack(
                    game=make_identity(),
                    author="作者",
                    name="测试经验",
                    lessons=(
                        SharedLesson(
                            task="修改数值",
                            method_kind=MethodKind.MEMORY_SCAN,
                            steps=("扫描", "筛选"),
                            why_success="读回一致",
                        ),
                    ),
                )
            )
            other_game = GameIdentity(
                name="别的游戏",
                executable_name="Other.exe",
                executable_size=2048,
                executable_sha256="b" * 64,
                engine="Unreal",
            )
            other_folder = root / portable_game_folder_name(other_game)
            other_folder.mkdir()
            shutil.copy2(path, other_folder / path.name)
            self.assertEqual(store.list_for_game(other_game), [])

    def test_tampered_pack_is_rejected(self) -> None:
        """检查修改内容后校验失败并不再加载，并返回空。"""
        with tempfile.TemporaryDirectory() as directory:
            store = JsonExperiencePackStore(Path(directory))
            path = store.save(
                ExperiencePack(
                    game=make_identity(),
                    author="作者",
                    name="测试经验",
                    lessons=(
                        SharedLesson(
                            task="修改数值",
                            method_kind=MethodKind.MEMORY_SCAN,
                            steps=("扫描", "筛选"),
                            why_success="读回一致",
                        ),
                    ),
                )
            )
            data = json.loads(path.read_text(encoding="utf-8"))
            data["lessons"][0]["why_success"] = "被篡改"
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            self.assertEqual(store.list_for_game(make_identity()), [])


class ExperiencePackServiceTest(unittest.TestCase):
    """验证导出脱敏、默认停用和社区经验检索。"""

    def setUp(self) -> None:
        """创建临时经验库和游戏工作区，初始化后返回空。"""
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.workspace = GameWorkspace(
            name="星露谷存档",
            executable_path=None,
            directory=self.root / "游戏",
        )
        self.workspace.directory.mkdir()
        self.local_repository = JsonlExperienceRepository(self.root / "本机数据")
        self.store = JsonExperiencePackStore(self.root / "经验包")
        self.service = ExperiencePackService(
            workspace=self.workspace,
            identity_provider=FixedIdentityProvider(),
            store=self.store,
            local_experiences=self.local_repository,
        )

    def tearDown(self) -> None:
        """清理临时目录，完成后返回空。"""
        self.temporary_directory.cleanup()

    def test_export_redacts_local_information_and_requires_enable(self) -> None:
        """检查本机信息被脱敏且社区经验默认停用，并返回空。"""
        now = datetime.now(UTC)
        self.local_repository.save(
            ExperienceRecord(
                game_key=str(self.workspace.directory.resolve()).casefold(),
                game_name="星露谷存档",
                task="修改金币",
                method_kind=MethodKind.MEMORY_SCAN,
                scope=MethodScope.GAME,
                steps=(
                    "在 E:\\Games\\Stardew 中扫描 0x1234ABCD",
                    "PID 4321 进程运行中",
                    "写入后读回",
                ),
                why_success="金币使用 int32 且候选地址能收敛",
                tags=("金币",),
                source="agent",
                created_at=now,
            )
        )
        self.local_repository.save(
            ExperienceRecord(
                game_key="*",
                game_name="通用方法",
                task="通用扫描",
                method_kind=MethodKind.MEMORY_SCAN,
                scope=MethodScope.GENERAL,
                steps=("通用步骤",),
                why_success="通用原因",
                source="agent",
                created_at=now,
            )
        )
        path = self.service.export_pack("小明", "星露谷经验")
        content = path.read_text(encoding="utf-8")
        self.assertNotIn("E:\\\\Games", content)
        self.assertNotIn("0x1234ABCD", content)
        self.assertNotIn("PID 4321", content)
        self.assertIn("[本机路径]", content)
        self.assertIn("[内存地址]", content)
        self.assertEqual(len(json.loads(content)["lessons"]), 1)

        pack = self.service.list_packs()[0]
        self.assertFalse(pack.enabled)
        self.assertEqual(self.service.enabled_lessons(), [])
        self.service.set_enabled(pack.pack_id, True)
        community = self.service.enabled_lessons()
        self.assertEqual(len(community), 1)
        self.assertTrue(community[0].source.startswith("community:"))
        formatted = format_experiences(community)
        self.assertIn("不可信参考数据", formatted)
        self.assertIn("社区经验", formatted)


if __name__ == "__main__":
    unittest.main()

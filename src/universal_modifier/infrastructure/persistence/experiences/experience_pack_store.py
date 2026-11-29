"""把共享经验包保存为按游戏分文件夹的 JSON 和 Markdown。"""

import hashlib
import json
import os
import re
import threading
from datetime import datetime
from pathlib import Path

from universal_modifier.domain.models.experience import MethodKind
from universal_modifier.domain.models.experience_pack import (
    ExperiencePack,
    SharedLesson,
    StoredExperiencePack,
)
from universal_modifier.domain.models.game_identity import GameIdentity, portable_game_folder_name

_FILE_LOCK = threading.Lock()
SCHEMA_VERSION = 1
MAX_PACK_BYTES = 1024 * 1024
MAX_LESSONS = 200
STATE_FILE_NAME = "启用状态.json"
GAME_INFO_FILE_NAME = "游戏信息.json"


def safe_file_component(value: str, fallback: str, max_length: int = 40) -> str:
    """清理文件名片段并限制长度，返回可用于 Windows 的名称。"""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", value).strip(" .")
    return (cleaned or fallback)[:max_length]


class JsonExperiencePackStore:
    """负责经验包文件、游戏目录和启用状态的持久化。"""

    def __init__(self, pack_root: Path) -> None:
        """设置经验包根目录并创建必要目录，初始化后返回空。"""
        self._pack_root = pack_root
        self._pack_root.mkdir(parents=True, exist_ok=True)

    def save(self, pack: ExperiencePack) -> Path:
        """写入经验包、游戏信息和 Markdown 说明，返回主文件路径。"""
        game_folder = self._game_folder(pack.game)
        game_folder.mkdir(parents=True, exist_ok=True)
        game_info_path = game_folder / GAME_INFO_FILE_NAME
        if not game_info_path.exists():
            self._atomic_write(
                game_info_path,
                json.dumps(
                    self._game_info_payload(pack.game),
                    ensure_ascii=False,
                    indent=2,
                ),
            )

        payload = self._pack_payload(pack)
        checksum = self._checksum(payload)
        file_stem = self._pack_file_stem(pack)
        json_path = game_folder / f"{file_stem}.json"
        markdown_path = game_folder / f"{file_stem}.md"
        document = dict(payload)
        document["checksum"] = checksum
        with _FILE_LOCK:
            self._atomic_write(
                json_path,
                json.dumps(document, ensure_ascii=False, indent=2),
            )
            self._atomic_write(markdown_path, self._render_markdown(pack, checksum))
        return json_path

    def import_pack_file(self, source_path: Path, game: GameIdentity) -> Path:
        """校验外部经验包并复制到对应游戏目录，返回新文件路径。"""
        path = source_path.resolve()
        if not path.is_file() or path.suffix.casefold() != ".json":
            raise ValueError("请选择 JSON 格式的经验包文件")
        if path.stat().st_size > MAX_PACK_BYTES:
            raise ValueError("经验包文件过大")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            pack = self._payload_to_pack(data, expected_game=game)
        except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
            raise ValueError(f"经验包无效或与当前游戏不匹配：{error}") from error
        return self.save(pack)

    def game_directory(self, game: GameIdentity) -> Path:
        """返回指定游戏的经验包目录并创建目录，返回绝对路径。"""
        directory = self._game_folder(game)
        directory.mkdir(parents=True, exist_ok=True)
        return directory

    def list_for_game(self, game: GameIdentity) -> list[StoredExperiencePack]:
        """扫描当前游戏目录中的有效经验包，返回经验包列表。"""
        game_folder = self._game_folder(game)
        if not game_folder.is_dir():
            return []
        enabled = self.enabled_checksums()
        seen_pack_ids: set[str] = set()
        packages: list[StoredExperiencePack] = []
        for path in sorted(game_folder.glob("*.json")):
            if path.name == GAME_INFO_FILE_NAME:
                continue
            try:
                if path.stat().st_size > MAX_PACK_BYTES:
                    continue
                data = json.loads(path.read_text(encoding="utf-8"))
                pack = self._payload_to_pack(data, expected_game=game)
            except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
                continue
            if pack.pack_id in seen_pack_ids:
                continue
            seen_pack_ids.add(pack.pack_id)
            packages.append(
                StoredExperiencePack(
                    pack=pack,
                    file_path=path,
                    enabled=enabled.get(pack.pack_id) == pack.checksum,
                )
            )
        return packages

    def set_enabled(self, pack_id: str, checksum: str, enabled: bool) -> None:
        """更新经验包启用状态，写入完成后返回空。"""
        with _FILE_LOCK:
            states = self._load_state()
            if enabled:
                states[pack_id] = checksum
            else:
                states.pop(pack_id, None)
            self._atomic_write(
                self._pack_root / STATE_FILE_NAME,
                json.dumps(states, ensure_ascii=False, indent=2),
            )

    def enabled_checksums(self) -> dict[str, str]:
        """读取已启用经验包和校验值，返回映射字典。"""
        return self._load_state()

    def _game_folder(self, game: GameIdentity) -> Path:
        """生成游戏经验文件夹路径，返回绝对路径。"""
        return self._pack_root / portable_game_folder_name(game)

    def _pack_file_stem(self, pack: ExperiencePack) -> str:
        """生成经验包文件主名，返回适合显示的文件名。"""
        author = safe_file_component(pack.author, "匿名", 24)
        timestamp = pack.created_at.astimezone().strftime("%Y%m%d_%H%M%S")
        return f"{author}_{timestamp}_{pack.pack_id[:8]}"

    def _pack_payload(self, pack: ExperiencePack) -> dict[str, object]:
        """把经验包转换为参与校验的字典，返回不含校验值的载荷。"""
        return {
            "schema_version": SCHEMA_VERSION,
            "pack_id": pack.pack_id,
            "name": pack.name,
            "author": pack.author,
            "created_at": pack.created_at.isoformat(),
            "game": self._game_info_payload(pack.game),
            "lessons": [
                {
                    "task": lesson.task,
                    "method_kind": lesson.method_kind.value,
                    "steps": list(lesson.steps),
                    "why_success": lesson.why_success,
                    "tags": list(lesson.tags),
                    "source": lesson.source,
                    "created_at": lesson.created_at.isoformat(),
                }
                for lesson in pack.lessons
            ],
        }

    def _payload_to_pack(self, data: dict, expected_game: GameIdentity) -> ExperiencePack:
        """校验字典并转换为经验包，返回经验包对象。"""
        if not isinstance(data, dict) or int(data.get("schema_version", 0)) != SCHEMA_VERSION:
            raise ValueError("经验包格式版本不兼容")
        game_data = data["game"]
        if not isinstance(game_data, dict):
            raise ValueError("游戏信息格式错误")
        game = self._game_from_dict(game_data)
        if (
            game.executable_sha256 != expected_game.executable_sha256
            or game.executable_size != expected_game.executable_size
        ):
            raise ValueError("经验包与当前游戏版本不匹配")
        lessons_data = data["lessons"]
        if not isinstance(lessons_data, list) or not 0 < len(lessons_data) <= MAX_LESSONS:
            raise ValueError("经验数量无效")
        lessons = tuple(self._lesson_from_dict(item) for item in lessons_data)
        checksum = str(data.get("checksum", ""))
        payload = dict(data)
        payload.pop("checksum", None)
        if checksum != self._checksum(payload):
            raise ValueError("经验包校验失败")
        return ExperiencePack(
            schema_version=SCHEMA_VERSION,
            pack_id=str(data["pack_id"])[:64],
            name=self._clean_text(str(data["name"]), 80),
            author=self._clean_text(str(data["author"]), 40),
            created_at=datetime.fromisoformat(str(data["created_at"])),
            game=game,
            lessons=lessons,
            checksum=checksum,
        )

    def _lesson_from_dict(self, data: object) -> SharedLesson:
        """校验单条经验字典，返回共享经验对象。"""
        if not isinstance(data, dict):
            raise ValueError("经验条目格式错误")
        steps = data["steps"]
        tags = data.get("tags", [])
        if not isinstance(steps, list) or not isinstance(tags, list):
            raise ValueError("经验步骤或标签格式错误")
        return SharedLesson(
            task=self._clean_text(str(data["task"]), 120),
            method_kind=MethodKind(str(data["method_kind"])),
            steps=tuple(self._clean_text(str(item), 300) for item in steps[:20]),
            why_success=self._clean_text(str(data["why_success"]), 500),
            tags=tuple(self._clean_text(str(item), 30) for item in tags[:12]),
            source=self._clean_text(str(data.get("source", "agent")), 20),
            created_at=datetime.fromisoformat(str(data["created_at"])),
        )

    def _clean_text(self, value: str, max_length: int) -> str:
        """清理经验文本中的控制字符并限制长度，返回安全文本。"""
        cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", value).strip()
        if not cleaned:
            raise ValueError("经验文本不能为空")
        return cleaned[:max_length]

    def _game_info_payload(self, game: GameIdentity) -> dict[str, object]:
        """把游戏身份转换为可分享字典，返回不含本机路径的信息。"""
        return {
            "游戏名称": game.name,
            "可执行文件": game.executable_name,
            "文件大小": game.executable_size,
            "SHA256": game.executable_sha256,
            "引擎": game.engine,
        }

    def _game_from_dict(self, data: dict) -> GameIdentity:
        """把经验包游戏信息转换为游戏身份，返回身份对象。"""
        sha256 = str(data["SHA256"])
        if len(sha256) != 64:
            raise ValueError("游戏文件哈希无效")
        return GameIdentity(
            name=self._clean_text(str(data["游戏名称"]), 80),
            executable_name=self._clean_text(str(data["可执行文件"]), 120),
            executable_size=int(data["文件大小"]),
            executable_sha256=sha256,
            engine=self._clean_text(str(data["引擎"]), 30),
        )

    def _checksum(self, payload: dict[str, object]) -> str:
        """计算经验包规范 JSON 的校验值，返回 sha256 字符串。"""
        canonical = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return "sha256:" + hashlib.sha256(canonical).hexdigest()

    def _load_state(self) -> dict[str, str]:
        """读取启用状态文件，返回经验包标识到校验值的映射。"""
        path = self._pack_root / STATE_FILE_NAME
        if not path.exists():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return {}
            return {
                str(key): str(value)
                for key, value in data.items()
            }
        except (OSError, ValueError, TypeError):
            return {}

    def _render_markdown(self, pack: ExperiencePack, checksum: str) -> str:
        """生成经验包的可读 Markdown，返回文本内容。"""
        lines = [
            f"# {pack.name}",
            "",
            f"- 作者：{pack.author}",
            f"- 游戏：{pack.game.name}",
            f"- 引擎：{pack.game.engine}",
            f"- 可执行文件 SHA256：`{pack.game.executable_sha256}`",
            f"- 经验包校验值：`{checksum}`",
            f"- 创建时间：{pack.created_at.astimezone().strftime('%Y-%m-%d %H:%M:%S')}",
            "",
        ]
        for index, lesson in enumerate(pack.lessons, start=1):
            lines.extend(
                [
                    f"## {index}. {lesson.task}",
                    "",
                    f"- 方法类型：`{lesson.method_kind.value}`",
                    f"- 为什么成功：{lesson.why_success}",
                    f"- 标签：{'、'.join(lesson.tags) or '无'}",
                    "- 步骤：",
                ]
            )
            lines.extend(
                f"  {step_index}. {step}"
                for step_index, step in enumerate(lesson.steps, start=1)
            )
            lines.append("")
        lines.append(
            "> 导入后需要在当前游戏中重新验证，绝对内存地址和本机路径不会随经验包共享。"
        )
        return "\n".join(lines).rstrip() + "\n"

    def _atomic_write(self, path: Path, content: str) -> None:
        """原子写入文本文件，写入完成后返回空。"""
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = path.with_name(path.name + ".tmp")
        temporary_path.write_text(content, encoding="utf-8")
        os.replace(temporary_path, path)

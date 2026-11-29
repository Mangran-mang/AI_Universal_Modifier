"""模型预设、自定义接口和非敏感设置存储。"""

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import urlparse

CUSTOM_MODEL_PRESET_ID = "custom"


@dataclass(frozen=True, slots=True)
class ModelPreset:
    """描述一个展示给用户选择的模型预设。"""

    preset_id: str
    display_name: str
    model_name: str
    base_url: str
    description: str
    is_custom: bool = False


@dataclass(frozen=True, slots=True)
class ModelSettings:
    """保存模型标识、接口地址和非敏感模型选择。"""

    preset_id: str
    display_name: str
    model_name: str
    base_url: str = ""

    @classmethod
    def from_preset(cls, preset: ModelPreset) -> "ModelSettings":
        """从模型预设创建用户设置，并返回设置对象。"""
        return cls(
            preset_id=preset.preset_id,
            display_name=preset.display_name,
            model_name=preset.model_name,
            base_url=preset.base_url,
        )


MODEL_PRESETS = (
    ModelPreset(
        preset_id="deepseek-flash",
        display_name="deepseek-flash",
        model_name="deepseek-flash",
        base_url="https://api.deepseek.com",
        description="DeepSeek 当前官方推荐的 Flash 模型名称，速度快、成本低。",
    ),
    ModelPreset(
        preset_id="deepseek-v4-pro",
        display_name="deepseek-v4-pro",
        model_name="deepseek-v4-pro",
        base_url="https://api.deepseek.com",
        description="DeepSeek V4 Pro，复杂游戏分析和工具调用能力更强。",
    ),
    ModelPreset(
        preset_id="deepseek-v4-flash",
        display_name="deepseek-v4-flash",
        model_name="deepseek-v4-flash",
        base_url="https://api.deepseek.com",
        description="旧版 Flash 模型别名，官方仍接受，实际由 V4.1-Flash 提供服务。",
    ),
    ModelPreset(
        preset_id="qwen-plus",
        display_name="qwen-plus",
        model_name="qwen-plus",
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        description="通义千问模型，中文理解和工具调用能力均衡。",
    ),
    ModelPreset(
        preset_id=CUSTOM_MODEL_PRESET_ID,
        display_name="自定义模型",
        model_name="",
        base_url="",
        description="填写任意 OpenAI 兼容服务的模型标识和接口地址。",
        is_custom=True,
    ),
)

LEGACY_MODEL_ALIASES = {
    "deepseek-chat": "deepseek-flash",
    "deepseek-reasoner": "deepseek-flash",
}


def find_preset(preset_id: str) -> ModelPreset | None:
    """按标识查找模型预设，并返回预设或空值。"""
    return next((preset for preset in MODEL_PRESETS if preset.preset_id == preset_id), None)


def is_valid_base_url(base_url: str) -> bool:
    """检查接口地址是否为有效 HTTP 地址，并返回对应布尔值。"""
    value = base_url.strip()
    if not value or any(character.isspace() for character in value):
        return False
    parsed = urlparse(value)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


class ModelSettingsStore:
    """把模型选择保存为本地 JSON，不保存任何接口密钥。"""

    def __init__(self, config_path: Path) -> None:
        """接收配置文件路径，初始化存储对象并返回空。"""
        self._config_path = config_path

    def load(self) -> ModelSettings | None:
        """读取并规范化模型设置，首次启动或配置无效时返回空值。"""
        if not self._config_path.exists():
            return None
        try:
            data = json.loads(self._config_path.read_text(encoding="utf-8"))
            saved_preset_id = str(data["preset_id"])
            preset_id = LEGACY_MODEL_ALIASES.get(saved_preset_id, saved_preset_id)
            preset = find_preset(preset_id)
            saved_url = str(data.get("base_url", "")).strip()

            if preset is not None and not preset.is_custom:
                return ModelSettings(
                    preset_id=preset.preset_id,
                    display_name=preset.display_name,
                    model_name=preset.model_name,
                    base_url=saved_url or preset.base_url,
                )

            model_name = str(data["model_name"]).strip()
            base_url = saved_url
            if not model_name or not is_valid_base_url(base_url):
                return None
            return ModelSettings(
                preset_id=CUSTOM_MODEL_PRESET_ID,
                display_name=model_name,
                model_name=model_name,
                base_url=base_url,
            )
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def save(self, settings: ModelSettings) -> None:
        """保存非敏感模型设置，写入完成后返回空。"""
        self._config_path.parent.mkdir(parents=True, exist_ok=True)
        content = json.dumps(asdict(settings), ensure_ascii=False, indent=2)
        self._config_path.write_text(content, encoding="utf-8")

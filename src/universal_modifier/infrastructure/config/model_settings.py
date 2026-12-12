"""模型预设、自定义接口和非敏感设置存储。"""

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import urlparse

CUSTOM_MODEL_PRESET_ID = "custom"

# 思考强度：DeepSeek 官方 OpenAI 格式支持 low / high / max，默认 high。
REASONING_EFFORT_OPTIONS = ("low", "high", "max")
REASONING_EFFORT_LABELS = {
    "low": "低（响应快）",
    "high": "高（默认）",
    "max": "最高（复杂分析）",
}
# 输出上限候选，0 表示不指定，由服务端按模型默认值处理。
MAX_OUTPUT_TOKEN_OPTIONS = (0, 1024, 2048, 4096, 8192)
# 每轮带入的历史消息条数候选。
CONTEXT_MESSAGE_OPTIONS = (8, 16, 24, 32)
DEFAULT_CONTEXT_MESSAGES = 16
# 上下文条数硬上限：再多会明显挤占工具结果和输出预算。
CONTEXT_MESSAGE_HARD_LIMIT = 40


def normalize_reasoning_effort(value: object) -> str:
    """把配置里的思考强度收敛到允许取值，返回合法字符串。"""
    text = str(value or "").strip().casefold()
    return text if text in REASONING_EFFORT_OPTIONS else "high"


def normalize_bounded_int(value: object, default: int, minimum: int, maximum: int) -> int:
    """把配置里的整数收敛到区间内，非法时返回默认值。"""
    try:
        parsed = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    return max(minimum, min(parsed, maximum))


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
    """保存模型标识、接口地址和非敏感模型选择。

    思考开关、思考强度、输出上限和上下文条数属于生成参数，
    和模型选择一起存进 `设置.json`，都不涉及密钥。
    """

    preset_id: str
    display_name: str
    model_name: str
    base_url: str = ""
    thinking_enabled: bool = True
    reasoning_effort: str = "high"
    max_output_tokens: int = 0
    context_messages: int = DEFAULT_CONTEXT_MESSAGES
    web_search_enabled: bool = False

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
            generation = self._generation_options(data)

            if preset is not None and not preset.is_custom:
                return ModelSettings(
                    preset_id=preset.preset_id,
                    display_name=preset.display_name,
                    model_name=preset.model_name,
                    base_url=saved_url or preset.base_url,
                    **generation,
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
                **generation,
            )
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _generation_options(self, data: dict) -> dict[str, object]:
        """读取生成参数，缺字段时回退默认值，返回关键字字典。"""
        enabled = data.get("thinking_enabled", True)
        return {
            "web_search_enabled": data.get("web_search_enabled") is True,
            "thinking_enabled": enabled if isinstance(enabled, bool) else True,
            "reasoning_effort": normalize_reasoning_effort(data.get("reasoning_effort")),
            "max_output_tokens": normalize_bounded_int(
                data.get("max_output_tokens"), 0, 0, 32768
            ),
            "context_messages": normalize_bounded_int(
                data.get("context_messages"),
                DEFAULT_CONTEXT_MESSAGES,
                2,
                CONTEXT_MESSAGE_HARD_LIMIT,
            ),
        }

    def save(self, settings: ModelSettings) -> None:
        """保存非敏感模型设置，写入完成后返回空。"""
        self._config_path.parent.mkdir(parents=True, exist_ok=True)
        content = json.dumps(asdict(settings), ensure_ascii=False, indent=2)
        self._config_path.write_text(content, encoding="utf-8")

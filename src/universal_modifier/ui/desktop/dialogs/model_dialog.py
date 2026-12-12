"""首次启动和设置按钮共用的模型选择对话框。"""

from collections.abc import Callable, Mapping, Sequence

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from universal_modifier.domain.models.write_manifest import WriteManifestEntry
from universal_modifier.infrastructure.config.model_settings import (
    CONTEXT_MESSAGE_OPTIONS,
    CUSTOM_MODEL_PRESET_ID,
    DEFAULT_CONTEXT_MESSAGES,
    MAX_OUTPUT_TOKEN_OPTIONS,
    MODEL_PRESETS,
    REASONING_EFFORT_LABELS,
    REASONING_EFFORT_OPTIONS,
    ModelPreset,
    ModelSettings,
    is_valid_base_url,
)
from universal_modifier.ui.desktop.dialogs.write_manifest_dialog import (
    WriteManifestDialog,
)


class ModelSettingsDialog(QDialog):
    """选择预设或自定义模型，并填写接口地址和 API Key。"""

    def __init__(
        self,
        current: ModelSettings | None = None,
        first_launch: bool = False,
        api_keys: Mapping[str, str] | None = None,
        parent: QWidget | None = None,
        manifest_reader: Callable[[], Sequence[WriteManifestEntry]] | None = None,
        data_directory_text: str = "",
    ) -> None:
        """构建模型、接口地址和密钥表单，初始化后返回空。"""
        super().__init__(parent)
        self._api_keys = dict(api_keys or {})
        self._form_drafts: dict[str, tuple[str, str, str]] = {}
        self._active_preset_id: str | None = None
        self._api_key_skipped = False
        self._manifest_reader = manifest_reader
        self._data_directory_text = data_directory_text
        self.setWindowTitle("模型设置")
        self.setMinimumWidth(520)
        self.setMinimumHeight(510)
        self.setModal(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 26, 28, 22)
        layout.setSpacing(9)

        title = QLabel("欢迎使用 AI 万能修改器" if first_launch else "选择模型")
        title.setObjectName("PanelTitle")
        description = QLabel("可选择预设，也可选择“自定义模型”填写自己的模型标识、接口地址和 API Key。")
        description.setObjectName("Description")
        description.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(description)
        layout.addSpacing(4)

        model_label = QLabel("模型")
        model_label.setObjectName("SectionTitle")
        self.model_combo = QComboBox()
        for preset in MODEL_PRESETS:
            self.model_combo.addItem(preset.display_name, preset)
        layout.addWidget(model_label)
        layout.addWidget(self.model_combo)

        self.model_detail = QLabel()
        self.model_detail.setObjectName("Muted")
        self.model_detail.setWordWrap(True)
        layout.addWidget(self.model_detail)

        model_id_label = QLabel("模型标识")
        model_id_label.setObjectName("SectionTitle")
        self.model_id_input = QLineEdit()
        self.model_id_input.setPlaceholderText("例如：my-model-name")
        layout.addWidget(model_id_label)
        layout.addWidget(self.model_id_input)

        base_url_label = QLabel("接口地址 Base URL")
        base_url_label.setObjectName("SectionTitle")
        self.base_url_input = QLineEdit()
        self.base_url_input.setPlaceholderText("例如：https://api.example.com/v1")
        layout.addWidget(base_url_label)
        layout.addWidget(self.base_url_input)

        key_label = QLabel("API Key")
        key_label.setObjectName("SectionTitle")
        self.api_key_input = QLineEdit()
        self.api_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_input.setClearButtonEnabled(True)
        self.api_key_input.setPlaceholderText("粘贴模型服务商提供的 API Key")
        self.api_key_input.returnPressed.connect(self.accept_settings)
        layout.addWidget(key_label)
        layout.addWidget(self.api_key_input)
        self.key_error = QLabel("")
        self.key_error.setObjectName("ErrorText")
        layout.addWidget(self.key_error)

        params_label = QLabel("生成参数")
        params_label.setObjectName("SectionTitle")
        layout.addWidget(params_label)
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        thinking_label = QLabel("思考强度")
        thinking_label.setObjectName("Muted")
        self.thinking_combo = QComboBox()
        self.thinking_combo.addItem("关闭思考（最快）", "")
        for effort in REASONING_EFFORT_OPTIONS:
            self.thinking_combo.addItem(REASONING_EFFORT_LABELS[effort], effort)
        output_label = QLabel("输出上限")
        output_label.setObjectName("Muted")
        self.output_combo = QComboBox()
        for tokens in MAX_OUTPUT_TOKEN_OPTIONS:
            label = "不限制" if tokens == 0 else f"{tokens} tokens"
            self.output_combo.addItem(label, tokens)
        context_label = QLabel("上下文条数")
        context_label.setObjectName("Muted")
        self.context_combo = QComboBox()
        for count in CONTEXT_MESSAGE_OPTIONS:
            self.context_combo.addItem(f"{count} 条", count)
        grid.addWidget(thinking_label, 0, 0)
        grid.addWidget(self.thinking_combo, 0, 1)
        grid.addWidget(output_label, 0, 2)
        grid.addWidget(self.output_combo, 0, 3)
        grid.addWidget(context_label, 1, 0)
        grid.addWidget(self.context_combo, 1, 1)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        layout.addLayout(grid)
        params_hint = QLabel(
            "思考强度只对 DeepSeek 预设生效；关闭后响应更快，复杂问题更容易走错路线。"
            "上下文条数决定每轮带多少历史消息。"
        )
        params_hint.setObjectName("Muted")
        params_hint.setWordWrap(True)
        layout.addWidget(params_hint)

        note = QFrame()
        note.setObjectName("SelectionCard")
        note_layout = QVBoxLayout(note)
        note_layout.setContentsMargins(13, 9, 13, 9)
        note_text = QLabel("API Key 保存在 Windows 凭据管理器，不会写入本地配置文件。")
        note_text.setObjectName("Muted")
        note_text.setWordWrap(True)
        note_layout.addWidget(note_text)
        self.search_checkbox = QCheckBox("允许向必应或 DuckDuckGo 发送游戏资料搜索词")
        self.search_checkbox.setChecked(bool(current and current.web_search_enabled))
        note_layout.addWidget(self.search_checkbox)
        layout.addWidget(note)

        if manifest_reader is not None:
            manifest_row = QHBoxLayout()
            self.manifest_button = QPushButton("我改过哪些文件")
            self.manifest_button.setObjectName("SecondaryButton")
            self.manifest_button.setToolTip("查看本工具写入过的游戏文件和备份位置")
            self.manifest_button.clicked.connect(self.open_write_manifest)
            manifest_row.addWidget(self.manifest_button)
            manifest_row.addStretch(1)
            layout.addLayout(manifest_row)

        button_row = QHBoxLayout()
        self.skip_button = QPushButton("跳过，稍后配置")
        self.skip_button.setObjectName("SecondaryButton")
        self.skip_button.clicked.connect(self.skip_api_key)
        self.confirm_button = QPushButton("保存并开始使用" if first_launch else "保存设置")
        self.confirm_button.setObjectName("PrimaryButton")
        self.confirm_button.clicked.connect(self.accept_settings)
        button_row.addWidget(self.skip_button)
        button_row.addStretch(1)
        button_row.addWidget(self.confirm_button)
        layout.addLayout(button_row)

        if current is not None:
            for index, preset in enumerate(MODEL_PRESETS):
                if preset.preset_id == current.preset_id:
                    self.model_combo.setCurrentIndex(index)
                    break
        self.model_combo.currentIndexChanged.connect(self.update_description)
        self.update_description()
        if current is not None:
            self.model_id_input.setText(current.model_name)
            if current.base_url:
                self.base_url_input.setText(current.base_url)
        self.apply_generation_settings(current)

    @staticmethod
    def _select_nearest(combo: QComboBox, value: int) -> None:
        """把下拉框选到最接近给定数字的选项，完成后返回空。"""
        options = [combo.itemData(index) for index in range(combo.count())]
        if not options:
            return
        nearest = min(options, key=lambda item: abs(int(item) - value))
        combo.setCurrentIndex(combo.findData(nearest))

    def apply_generation_settings(self, current: ModelSettings | None = None) -> None:
        """把已保存的生成参数回填到下拉框，没有历史设置时用代码默认值。"""
        effort = "high"
        enabled = True
        max_output = 0
        context = DEFAULT_CONTEXT_MESSAGES
        if current is not None:
            effort = current.reasoning_effort
            enabled = current.thinking_enabled
            max_output = current.max_output_tokens
            context = current.context_messages
        index = self.thinking_combo.findData(effort if enabled else "")
        self.thinking_combo.setCurrentIndex(max(0, index))
        self._select_nearest(self.output_combo, max_output)
        self._select_nearest(self.context_combo, context)

    def selected_generation_options(self) -> dict[str, object]:
        """读取生成参数下拉框，返回可传给模型设置的关键字字典。"""
        effort = self.thinking_combo.currentData()
        output = self.output_combo.currentData()
        context = self.context_combo.currentData()
        return {
            "web_search_enabled": self.search_checkbox.isChecked(),
            "thinking_enabled": bool(effort),
            "reasoning_effort": str(effort) if effort else "high",
            "max_output_tokens": int(output) if output is not None else 0,
            "context_messages": (
                int(context) if context is not None else DEFAULT_CONTEXT_MESSAGES
            ),
        }

    def open_write_manifest(self) -> None:
        """打开写入清单，列出本工具改过的文件和备份，完成后返回空。"""
        if self._manifest_reader is None:
            return
        try:
            entries = self._manifest_reader()
        except (OSError, RuntimeError, ValueError):
            entries = []
        dialog = WriteManifestDialog(
            entries,
            self._data_directory_text,
            self,
        )
        dialog.exec()

    def update_description(self, _index: int | None = None) -> None:
        """同步当前预设的说明、模型标识、接口地址和密钥，更新后返回空。"""
        preset = self.model_combo.currentData()
        if not isinstance(preset, ModelPreset):
            return
        if self._active_preset_id is not None:
            self._form_drafts[self._active_preset_id] = (
                self.model_id_input.text(), self.base_url_input.text(), self.api_key_input.text()
            )
        self._active_preset_id = preset.preset_id
        model_name, base_url, api_key = self._form_drafts.get(
            preset.preset_id,
            (preset.model_name, preset.base_url, self._api_keys.get(preset.preset_id, "")),
        )
        self.model_detail.setText(preset.description)
        self.model_id_input.setText(model_name)
        self.model_id_input.setReadOnly(not preset.is_custom)
        self.base_url_input.setText(base_url)
        self.api_key_input.setText(api_key)
        self.key_error.clear()
        if preset.is_custom:
            self.model_id_input.setFocus()

    def validate_model_fields(self) -> bool:
        """校验模型标识和接口地址，合法返回真，否则显示错误并返回假。"""
        if not self.model_id_input.text().strip():
            self.key_error.setText("请填写模型标识")
            self.model_id_input.setFocus()
            return False
        if not is_valid_base_url(self.base_url_input.text()):
            self.key_error.setText("请填写以 http:// 或 https:// 开头的有效接口地址")
            self.base_url_input.setFocus()
            return False
        self.key_error.clear()
        return True

    def selected_settings(self) -> ModelSettings:
        """读取当前表单，并返回可保存的模型设置。"""
        preset = self.model_combo.currentData()
        model_name = self.model_id_input.text().strip()
        base_url = self.base_url_input.text().strip()
        if not isinstance(preset, ModelPreset):
            return ModelSettings(
                preset_id=CUSTOM_MODEL_PRESET_ID,
                display_name=model_name,
                model_name=model_name,
                base_url=base_url,
                **self.selected_generation_options(),
            )
        if preset.is_custom:
            return ModelSettings(
                preset_id=CUSTOM_MODEL_PRESET_ID,
                display_name=model_name,
                model_name=model_name,
                base_url=base_url,
                **self.selected_generation_options(),
            )
        return ModelSettings(
            preset_id=preset.preset_id,
            display_name=preset.display_name,
            model_name=preset.model_name,
            base_url=base_url,
            **self.selected_generation_options(),
        )

    def selected_api_key(self) -> str:
        """读取用户填写的密钥，并返回去除首尾空白后的文本。"""
        return self.api_key_input.text().strip()

    def accept_settings(self) -> None:
        """校验模型、接口和密钥后保存，校验失败时提示用户。"""
        if not self.validate_model_fields():
            return
        if not self.selected_api_key():
            self.key_error.setText("请填写 API Key，或点击“跳过，稍后配置”")
            self.api_key_input.setFocus()
            return
        self.accept()

    def skip_api_key(self) -> None:
        """校验模型和接口后跳过密钥，完成设置后返回空。"""
        if not self.validate_model_fields():
            return
        self._api_key_skipped = True
        self.accept()

    def api_key_was_skipped(self) -> bool:
        """判断用户是否点击了跳过密钥，并返回对应布尔值。"""
        return self._api_key_skipped

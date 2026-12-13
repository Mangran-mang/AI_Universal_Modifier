"""右侧生成修改器和动态输入控件面板。"""

import math

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedLayout,
    QVBoxLayout,
    QWidget,
)

from universal_modifier.domain.models.modifier import (
    EffectStatus,
    ModifierDefinition,
    ModifierField,
    ModifierScalar,
    ModifierValueType,
    PersistenceStatus,
)
from universal_modifier.ui.desktop.symbols import symbol
from universal_modifier.ui.desktop.theme import active_palette

# 持久化状态到徽章语义级别的映射：让用户一眼看出这个修改器靠不靠谱。
_PERSISTENCE_LEVEL = {
    PersistenceStatus.STABLE: "success",
    PersistenceStatus.VERIFYING: "warning",
    PersistenceStatus.CANDIDATE: "warning",
    PersistenceStatus.TEMPORARY: "neutral",
    PersistenceStatus.EXPIRED: "danger",
}

# 持久化状态对应的图标名。
_PERSISTENCE_ICON = {
    PersistenceStatus.STABLE: "shield",
    PersistenceStatus.VERIFYING: "clock",
    PersistenceStatus.CANDIDATE: "clock",
    PersistenceStatus.TEMPORARY: "process",
    PersistenceStatus.EXPIRED: "alert",
}


class ScalarInput(QLineEdit):
    """允许用户手动输入整数或浮点数的空白文本框。"""

    def __init__(self, field: ModifierField, parent: QWidget | None = None) -> None:
        """保存字段规则并设置输入提示，初始化后返回空。"""
        super().__init__(parent)
        self._field = field
        placeholder = "请输入整数" if field.value_type is ModifierValueType.INTEGER else "请输入数字"
        self.setPlaceholderText(placeholder)
        self.setClearButtonEnabled(True)

    def value(self) -> int | float:
        """读取并校验用户输入，返回转换后的整数或浮点数。"""
        text = self.text().strip()
        if not text:
            raise ValueError(f"请输入{self._field.label}")
        try:
            if self._field.value_type is ModifierValueType.INTEGER:
                value: int | float = int(text)
            else:
                value = float(text)
        except ValueError:
            raise ValueError(f"{self._field.label}需要输入有效数字") from None
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError(f"{self._field.label}不能是无穷大或非数字")
        self._field.validate(value)
        return value


class ModifierPanel(QFrame):
    """展示空状态、分析状态和生成后的修改器控件。"""

    apply_requested = Signal(dict)
    validation_requested = Signal()
    lock_changed = Signal(bool)
    gold_mod_requested = Signal(int)
    campaign_gold_requested = Signal(object)
    effect_reported = Signal(bool)
    modifier_selected = Signal(str)
    rename_requested = Signal()
    delete_requested = Signal()
    backups_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        """构建修改器的三种显示状态，初始化后返回空。"""
        super().__init__(parent)
        self.setObjectName("Inspector")
        self.setMinimumWidth(280)
        self.editors: dict[str, QWidget] = {}
        self.field_buttons: dict[str, QPushButton] = {}
        self.current_definition: ModifierDefinition | None = None
        self.effect_check_id: str | None = None
        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(20, 22, 20, 18)
        outer_layout.setSpacing(14)

        heading = QHBoxLayout()
        heading.setSpacing(8)
        title = QLabel("我的修改器")
        title.setObjectName("InspectorTitle")
        heading.addWidget(title)
        heading.addStretch(1)
        backups = QPushButton("备份与恢复")
        backups.setObjectName("SmallButton")
        backups.clicked.connect(lambda: self.backups_requested.emit())
        heading.addWidget(backups)
        outer_layout.addLayout(heading)

        self.library = QFrame()
        row = QHBoxLayout(self.library)
        row.setContentsMargins(0, 0, 0, 0)
        self.selector = QComboBox()
        self.selector.setAccessibleName("选择修改器")
        self.selector.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.selector.activated.connect(lambda i: self.modifier_selected.emit(self.selector.itemData(i)))
        row.addWidget(self.selector, 1)
        more = QPushButton("管理")
        more.setObjectName("SmallButton")
        menu = QMenu(more)
        self.rename_action = menu.addAction("重命名")
        self.rename_action.triggered.connect(lambda: self.rename_requested.emit())
        self.delete_action = menu.addAction("删除此修改器")
        self.delete_action.triggered.connect(lambda: self.delete_requested.emit())
        more.setMenu(menu)
        row.addWidget(more)
        self.library.hide()
        outer_layout.addWidget(self.library)
        self._drafts: dict[str, dict[str, str | bool]] = {}
        self.gold_mod_card = self._create_gold_mod_card()
        self.gold_mod_card.hide()
        outer_layout.addWidget(self.gold_mod_card)

        self.stack = QStackedLayout()
        outer_layout.addLayout(self.stack, 1)
        self.empty_page = self._create_empty_page()
        self.pending_page, self.pending_text = self._create_pending_page()
        self.form_page = self._create_form_page()
        self.stack.addWidget(self.empty_page)
        self.stack.addWidget(self.pending_page)
        self.stack.addWidget(self.form_page)

        self.status_label = QLabel("")
        self.status_label.setObjectName("Muted")
        self.status_label.setWordWrap(True)
        outer_layout.addWidget(self.status_label)

    def _create_gold_mod_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("SelectionCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(15, 16, 15, 14)
        layout.setSpacing(12)
        title = QLabel("普通对局 · 开局金币")
        title.setObjectName("SectionTitle")
        layout.addWidget(title)
        self.gold_mod_help = QLabel(
            "只影响新开局的初始金币，不会改动当前对局里的余额。"
            "退出游戏后应用，下次从「开喷」新开一局时生效。"
        )
        self.gold_mod_help.setObjectName("Description")
        self.gold_mod_help.setWordWrap(True)
        layout.addWidget(self.gold_mod_help)

        input_row = QHBoxLayout()
        label = QLabel("基础金币")
        self.gold_mod_amount = QSpinBox()
        self.gold_mod_amount.setObjectName("CampaignAmount")
        self.gold_mod_amount.setGroupSeparatorShown(True)
        self.gold_mod_amount.setAlignment(Qt.AlignmentFlag.AlignRight)
        label.setBuddy(self.gold_mod_amount)
        input_row.addWidget(label)
        input_row.addWidget(self.gold_mod_amount, 1)
        layout.addLayout(input_row)

        self.campaign_button = QPushButton("应用到普通对局")
        self.campaign_button.setObjectName("PrimaryButton")
        self.campaign_button.clicked.connect(
            lambda: self.campaign_gold_requested.emit(self.gold_mod_amount.value())
        )
        layout.addWidget(self.campaign_button)
        extras = QHBoxLayout()
        self.restore_campaign_button = QPushButton("还原原版金币")
        self.restore_campaign_button.setObjectName("TextButton")
        self.restore_campaign_button.clicked.connect(lambda: self.campaign_gold_requested.emit(None))
        extras.addWidget(self.restore_campaign_button)
        extras.addStretch()
        more = QPushButton("更多")
        more.setObjectName("TextButton")
        menu = QMenu(more)
        self.gold_mod_action = menu.addAction("生成局内金币模组（玩 MOD 模式）")
        self.gold_mod_action.triggered.connect(
            lambda: self.gold_mod_requested.emit(self.gold_mod_amount.value())
        )
        more.setMenu(menu)
        extras.addWidget(more)
        layout.addLayout(extras)
        return card

    def enable_gold_mod(self, default: int, maximum: int) -> None:
        self.gold_mod_amount.setRange(1, maximum)
        self.gold_mod_amount.setValue(default)
        self.gold_mod_card.show()
        for label in self.empty_page.findChildren(QLabel):
            label.hide()

    def _create_empty_page(self) -> QWidget:
        """创建尚未生成修改器时的页面，并返回页面组件。"""
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addStretch(1)
        self.empty_icon = QLabel()
        self.empty_icon.setPixmap(symbol("wrench", 40, active_palette().accent))
        self.empty_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.empty_icon)
        layout.addSpacing(14)
        title = QLabel("还没有修改器")
        title.setObjectName("EmptyTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        description = QLabel("在左侧说出你想改的数值，\n生成的修改器会出现在这里。")
        description.setObjectName("Muted")
        description.setAlignment(Qt.AlignmentFlag.AlignCenter)
        description.setWordWrap(True)
        layout.addWidget(title)
        layout.addSpacing(8)
        layout.addWidget(description)
        layout.addStretch(1)
        return page

    def _create_pending_page(self) -> tuple[QWidget, QLabel]:
        """创建等待分析页面，并返回页面及其说明标签。"""
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        card = QFrame()
        card.setObjectName("PendingCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(18, 18, 18, 18)
        card_layout.setSpacing(10)
        heading = QHBoxLayout()
        heading.setSpacing(8)
        self.pending_icon = QLabel()
        self.pending_icon.setPixmap(symbol("sparkle", 18, active_palette().accent))
        heading.addWidget(self.pending_icon)
        title = QLabel("已记录修改目标")
        title.setObjectName("SelectionName")
        heading.addWidget(title)
        heading.addStretch(1)
        card_layout.addLayout(heading)
        text = QLabel()
        text.setObjectName("Muted")
        text.setWordWrap(True)
        card_layout.addWidget(text)
        layout.addWidget(card)
        layout.addStretch(1)
        return page, text

    def _create_form_page(self) -> QWidget:
        """创建动态修改器表单页面，并返回页面组件。"""
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self.modifier_name = QLabel()
        self.modifier_name.setObjectName("SectionTitle")
        self.modifier_name.setWordWrap(True)
        layout.addWidget(self.modifier_name)

        badge_row = QHBoxLayout()
        badge_row.setContentsMargins(0, 0, 0, 0)
        badge_row.setSpacing(6)
        self.badge_icon = QLabel()
        self.badge_icon.setFixedSize(16, 16)
        self.badge_icon.setScaledContents(True)
        badge_row.addWidget(self.badge_icon, 0, Qt.AlignmentFlag.AlignVCenter)
        self.persistence_badge = QLabel()
        self.persistence_badge.setObjectName("StatusBadge")
        # 徽章保持单行，避免在窄面板里折成两行破坏对齐。
        self.persistence_badge.setWordWrap(False)
        self.persistence_badge.setSizePolicy(
            QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed
        )
        badge_row.addWidget(self.persistence_badge)
        badge_row.addStretch(1)
        layout.addLayout(badge_row)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        container = QWidget()
        container.setObjectName("FieldContainer")
        self.form_layout = QVBoxLayout(container)
        self.form_layout.setContentsMargins(0, 2, 4, 2)
        self.form_layout.setSpacing(10)
        scroll.setWidget(container)
        layout.addWidget(scroll, 1)

        self.runtime_tip = QLabel("只改本局货币时，先进入对局。重开后请点「我开了新一局」。")
        self.runtime_tip.setObjectName("GameTip")
        self.runtime_tip.setWordWrap(True)
        layout.addWidget(self.runtime_tip)

        self.effect_check = QFrame()
        self.effect_check.setObjectName("NoteCard")
        effect_layout = QVBoxLayout(self.effect_check)
        effect_layout.setContentsMargins(14, 12, 14, 12)
        effect_layout.setSpacing(10)
        prompt = QLabel("回到游戏实际用一次这项数值，再确认效果。")
        prompt.setObjectName("Muted")
        prompt.setWordWrap(True)
        effect_layout.addWidget(prompt)
        choices = QHBoxLayout()
        choices.setSpacing(8)
        for label, effective, icon_name in (
            ("游戏内已生效", True, "check"),
            ("没有效果", False, "alert"),
        ):
            button = QPushButton(label)
            button.setObjectName("SmallButton")
            button.setIcon(symbol(icon_name, 14))
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(
                lambda _checked, selected=effective: self.effect_reported.emit(selected)
            )
            choices.addWidget(button)
        choices.addStretch(1)
        effect_layout.addLayout(choices)
        self.effect_check.hide()
        layout.addWidget(self.effect_check)

        self.validate_button = QPushButton("重启后验证并恢复")
        self.validate_button.setObjectName("SecondaryButton")
        self.validate_button.setIcon(symbol("shield", 15))
        self.validate_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.validate_button.clicked.connect(self.validation_requested.emit)
        self.validate_button.hide()
        layout.addWidget(self.validate_button)

        self.apply_button = QPushButton("一键应用全部修改")
        self.apply_button.setObjectName("PrimaryButton")
        self.apply_button.setIcon(symbol("sparkle", 15, active_palette().on_accent))
        self.apply_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.apply_button.clicked.connect(self.emit_values)
        layout.addWidget(self.apply_button)

        self.lock_button = QPushButton("锁定这些数值")
        self.lock_button.setObjectName("SecondaryButton")
        self.lock_button.setCheckable(True)
        self.lock_button.setIcon(symbol("unlock", 15))
        self.lock_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.lock_button.setToolTip(
            "游戏把数值改回去时自动重写，适合每次刷新都会重置的游戏"
        )
        self.lock_button.toggled.connect(self._on_lock_toggled)
        layout.addWidget(self.lock_button)
        return page

    def _on_lock_toggled(self, checked: bool) -> None:
        """切换锁定时更新按钮文案和图标并通知界面，完成后返回空。"""
        self.lock_button.setText("锁定中，正在持续保持" if checked else "锁定这些数值")
        self.lock_button.setIcon(symbol("lock" if checked else "unlock", 15))
        self.lock_changed.emit(checked)

    @property
    def is_locked(self) -> bool:
        """返回当前是否处于锁定状态。"""
        return self.lock_button.isChecked()

    def refresh_icons(self) -> None:
        """按当前主题重建面板内的图标，刷新完成后返回空。"""
        palette = active_palette()
        self.empty_icon.setPixmap(symbol("wrench", 40, palette.accent))
        self.pending_icon.setPixmap(symbol("sparkle", 18, palette.accent))
        self.validate_button.setIcon(symbol("shield", 15))
        self.apply_button.setIcon(symbol("sparkle", 15, palette.on_accent))
        self.lock_button.setIcon(
            symbol("lock" if self.lock_button.isChecked() else "unlock", 15)
        )
        self.campaign_button.setIcon(symbol("check", 15, palette.on_accent))
        definition = self.current_definition
        if definition is not None:
            self._sync_badge_icon(definition.persistence_status)

    def unlock(self) -> None:
        """取消锁定，未锁定时返回空。"""
        if self.lock_button.isChecked():
            self.lock_button.setChecked(False)

    def set_library(self, items: list[ModifierDefinition], selected: str) -> None:
        """按 ID 选择条目，同名项仍能独立操作。"""
        self.selector.clear()
        for item in sorted(items, key=lambda x: x.created_at, reverse=True):
            self.selector.addItem(item.name, item.id)
            index = self.selector.count() - 1
            self.selector.setItemData(index, item.persistence_text(), Qt.ItemDataRole.ToolTipRole)
        self.selector.setCurrentIndex(self.selector.findData(selected))
        self.library.setVisible(bool(items))

    def remember_draft(self) -> None:
        if self.current_definition is not None:
            self._drafts[self.current_definition.id] = {
                key: editor.isChecked() if isinstance(editor, QCheckBox) else editor.text()
                for key, editor in self.editors.items()
            }

    def discard_drafts(self) -> None:
        self._drafts.clear()

    def show_empty(self) -> None:
        """清空旧表单并切换到空状态，更新完成后返回空。"""
        self.clear_form()
        self.set_library([], "")
        self.status_label.clear()
        self.persistence_badge.clear()
        self.persistence_badge.hide()
        self.validate_button.hide()
        self.stack.setCurrentWidget(self.empty_page)

    def show_pending(self, target: str) -> None:
        """显示 AI 正在处理的目标，更新完成后返回空。"""
        self.pending_text.setText(
            f"“{target}”\n\nAI 正在分析游戏数据。找到稳定数值后，修改器会自动出现在这里。"
        )
        self.status_label.setText("正在后台分析，不会卡住界面。")
        self.persistence_badge.hide()
        self.validate_button.hide()
        self.stack.setCurrentWidget(self.pending_page)

    def show_waiting_result(self, message: str) -> None:
        """显示本轮未生成修改器的说明，更新完成后返回空。"""
        self.pending_text.setText(message)
        self.status_label.setText("可以继续在左侧对话中补充当前数值。")
        self.persistence_badge.hide()
        self.validate_button.hide()
        self.stack.setCurrentWidget(self.pending_page)

    def _create_editor(self, field: ModifierField) -> QWidget:
        """根据字段类型创建可编辑控件，并返回对应编辑器。"""
        if field.value_type in (ModifierValueType.INTEGER, ModifierValueType.FLOAT):
            return ScalarInput(field)
        if field.value_type is ModifierValueType.BOOLEAN:
            return QCheckBox("启用")
        editor = QLineEdit()
        editor.setPlaceholderText("请输入文本")
        return editor

    def clear_form(self) -> None:
        """移除旧修改器的全部输入控件，清理完成后返回空。"""
        while self.form_layout.count():
            item = self.form_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        self.unlock()
        self.editors.clear()
        self.field_buttons.clear()
        self.current_definition = None
        self.show_effect_check(None)

    def _create_field_row(self, field: ModifierField, editor: QWidget) -> QWidget:
        """创建带单项修改按钮的字段卡片，返回卡片组件。"""
        card = QFrame()
        card.setObjectName("FieldCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 12, 14, 13)
        layout.setSpacing(8)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(6)
        label = QLabel(field.label)
        label.setObjectName("FieldLabel")
        header.addWidget(label)
        header.addStretch(1)
        if field.description:
            hint = QLabel(field.description)
            hint.setObjectName("Hint")
            hint.setWordWrap(True)
            header.addWidget(hint, 1)
        layout.addLayout(header)

        controls = QHBoxLayout()
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(8)
        controls.addWidget(editor, 1)
        button = QPushButton("修改")
        button.setObjectName("SmallButton")
        button.setFixedSize(56, 30)
        button.setProperty("fieldKey", field.key)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(self.emit_single_value)
        controls.addWidget(button)
        self.field_buttons[field.key] = button
        layout.addLayout(controls)
        return card

    def show_definition(self, definition: ModifierDefinition) -> None:
        """根据修改器定义动态生成表单，更新完成后返回空。"""
        self.clear_form()
        self.modifier_name.setTextFormat(Qt.TextFormat.PlainText)
        self.modifier_name.setText(definition.name)
        self.modifier_name.setVisible(self.library.isHidden())
        self.selector.setToolTip(f"{definition.name} · {definition.persistence_text()}")
        draft = self._drafts.get(definition.id, {})
        text = definition.persistence_text()
        if definition.last_error:
            text = f"{text} · 上次检查未成功"
        self._apply_badge(definition.persistence_status, text)
        self.persistence_badge.show()
        persistent = definition.persistence_status in {
            PersistenceStatus.CANDIDATE,
            PersistenceStatus.VERIFYING,
            PersistenceStatus.STABLE,
        }
        self.validate_button.setVisible(persistent)
        self.validate_button.setText(
            "重新检查当前数值"
            if definition.persistence_status is PersistenceStatus.STABLE
            else "重启后验证并恢复"
        )
        expired = definition.persistence_status is PersistenceStatus.EXPIRED
        self.apply_button.setEnabled(not expired)
        self.apply_button.setText(
            "修改器已失效，请重新制作" if expired else "一键应用全部修改"
        )
        for field in definition.fields:
            editor = self._create_editor(field)
            if field.key in draft:
                if isinstance(editor, QCheckBox):
                    editor.setChecked(bool(draft[field.key]))
                else:
                    editor.setText(str(draft[field.key]))
            self.editors[field.key] = editor
            self.form_layout.addWidget(self._create_field_row(field, editor))
        self.form_layout.addStretch(1)
        self.current_definition = definition
        self.set_apply_busy(False)
        self.status_label.setText(
            "填写数值后试用，并在游戏里确认效果。"
            if definition.effect_status is EffectStatus.UNVERIFIED
            else "已通过游戏内验证。" if definition.effect_status is EffectStatus.CONFIRMED
            else "这项试用无效果，请继续向 AI 提供游戏画面上的当前数值。"
        )
        self.stack.setCurrentWidget(self.form_page)

    def _apply_badge(self, status: PersistenceStatus, text: str) -> None:
        """按持久化状态刷新徽章的语义色和文字，刷新后返回空。"""
        self.persistence_badge.setText(text)
        self.persistence_badge.setProperty("level", _PERSISTENCE_LEVEL[status])
        self.persistence_badge.style().unpolish(self.persistence_badge)
        self.persistence_badge.style().polish(self.persistence_badge)
        self._sync_badge_icon(status)

    def _sync_badge_icon(self, status: PersistenceStatus) -> None:
        """按状态和当前主题重建徽章前的图标，刷新完成后返回空。"""
        palette = active_palette()
        color = {
            "success": palette.success,
            "warning": palette.warning,
            "danger": palette.danger,
            "neutral": palette.text_secondary,
        }[_PERSISTENCE_LEVEL[status]]
        self.badge_icon.setPixmap(symbol(_PERSISTENCE_ICON[status], 14, color))

    def show_effect_check(self, check_id: str | None) -> None:
        self.effect_check_id = check_id
        self.effect_check.setVisible(check_id is not None)

    def _read_editor_value(self, editor: QWidget) -> ModifierScalar:
        """读取一个输入控件的值，返回对应修改值。"""
        if isinstance(editor, ScalarInput):
            return editor.value()
        if isinstance(editor, QCheckBox):
            return editor.isChecked()
        if isinstance(editor, QLineEdit):
            return editor.text()
        raise ValueError("这个修改项暂时无法读取")

    def collect_values(self) -> dict[str, ModifierScalar]:
        """读取并校验全部用户输入，返回字段到修改值的字典。"""
        return {
            key: self._read_editor_value(editor)
            for key, editor in self.editors.items()
        }

    def emit_single_value(self) -> None:
        """只校验并发送当前字段的值，完成后返回空。"""
        button = self.sender()
        if not isinstance(button, QPushButton):
            return
        key = str(button.property("fieldKey") or "")
        editor = self.editors.get(key)
        if not editor:
            return
        try:
            value = self._read_editor_value(editor)
        except ValueError as error:
            self.status_label.setText(str(error))
            return
        self.status_label.clear()
        self.apply_requested.emit({key: value})

    def emit_values(self) -> None:
        """校验并发送用户填写的修改值，输入无效时提示并返回空。"""
        if not self.apply_button.isEnabled():
            return
        try:
            values = self.collect_values()
        except ValueError as error:
            self.status_label.setText(str(error))
            return
        self.status_label.clear()
        self.apply_requested.emit(values)

    def set_apply_busy(self, busy: bool, message: str = "") -> None:
        """切换修改和验证按钮的等待状态，更新完成后返回空。"""
        expired = (
            self.current_definition is not None
            and self.current_definition.persistence_status is PersistenceStatus.EXPIRED
        )
        effect = self.current_definition.effect_status if self.current_definition is not None else None
        blocked = expired or effect is EffectStatus.INEFFECTIVE
        self.library.setEnabled(not busy)
        self.apply_button.setEnabled(not busy and not blocked)
        self.apply_button.setText(
            "请重新制作"
            if blocked
            else ("正在应用……" if busy else "一键应用全部修改")
        )
        self.validate_button.setEnabled(not busy and not blocked)
        self.lock_button.setEnabled(not blocked and effect in (None, EffectStatus.CONFIRMED))
        self.effect_check.setEnabled(not busy)
        for button in self.field_buttons.values():
            button.setEnabled(not busy and not blocked)
        if message:
            self.status_label.setText(message)

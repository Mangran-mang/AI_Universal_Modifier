"""按行编辑 INI 配置，只替换目标键的值，保留注释和其余格式。"""

import re
from collections.abc import Iterator

from universal_modifier.domain.models.modifier import ModifierScalar

MAX_DOCUMENT_CHARS = 8 * 1024 * 1024
SECTION_PATTERN = re.compile(r"^\s*\[(?P<name>[^\]]+)\]\s*$")
COMMENT_MARKS = (";", "#")


class IniDocument:
    """在内存副本中修改 INI 文本，渲染时只替换目标行。"""

    def __init__(self, text: str) -> None:
        """拆分原始文本并记录换行风格，初始化后返回空。"""
        if len(text) > MAX_DOCUMENT_CHARS:
            raise ValueError("这个文件太大，超出可编辑上限")
        self._lines = text.splitlines(keepends=True)
        self._newline = "\r\n" if "\r\n" in text else "\n"
        self._pending: dict[int, str] = {}

    def read(self, selector: tuple[str, ...]) -> ModifierScalar:
        """按节名和键名读取原始值文本，找不到时抛出值错误。"""
        section, key = self._split(selector)
        index = self._find_line(section, key)
        if index is None:
            raise ValueError(self._missing_message(section, key))
        return self._value_text(self._current_line(index))

    def numeric_fields(self) -> Iterator[tuple[tuple[str, ...], int | float]]:
        """按顺序遍历可通过现有选择器读取的 INI 数值。"""
        section = ""
        seen: set[tuple[str, str]] = set()
        for index in range(len(self._lines)):
            line = self._current_line(index).strip()
            if not line or line.startswith(COMMENT_MARKS):
                continue
            match = SECTION_PATTERN.match(line)
            if match:
                section = match.group("name").strip()
                continue
            key, separator, _ = line.partition("=")
            key = key.strip()
            identity = (section, key.casefold())
            if not separator or not key or identity in seen:
                continue
            seen.add(identity)
            value = self._value_text(line)
            try:
                number: int | float = int(value)
            except ValueError:
                try:
                    number = float(value)
                except ValueError:
                    continue
            yield (section, key) if section else (key,), number

    def write(self, selector: tuple[str, ...], value: ModifierScalar) -> None:
        """替换目标键的值，保留键名大小写和行内注释，完成后返回空。"""
        section, key = self._split(selector)
        index = self._find_line(section, key)
        if index is None:
            raise ValueError(self._missing_message(section, key))
        line = self._current_line(index)
        self._pending[index] = self._replace_value(line, self._format_value(value))

    def render(self) -> str:
        """把修改后的内容渲染成文本，返回字符串。"""
        return "".join(
            self._pending.get(index, line)
            for index, line in enumerate(self._lines)
        )

    def _current_line(self, index: int) -> str:
        """返回某一行当前生效的文本，未修改时返回原文。"""
        return self._pending.get(index, self._lines[index])

    def _split(self, selector: tuple[str, ...]) -> tuple[str, str]:
        """把字段路径拆成节名和键名，返回二元组。"""
        if len(selector) == 1:
            return "", selector[0]
        if len(selector) == 2:
            return selector[0], selector[1]
        raise ValueError("INI 字段位置只支持“节名、键名”两级")

    def _find_line(self, section: str, key: str) -> int | None:
        """定位目标键所在行号，找不到时返回空值。"""
        target_section = section.strip()
        target_key = key.strip().casefold()
        current_section = ""
        for index, raw in enumerate(self._lines):
            line = raw.strip()
            if not line or line[0] in COMMENT_MARKS:
                continue
            section_match = SECTION_PATTERN.match(raw)
            if section_match is not None:
                current_section = section_match.group("name").strip()
                continue
            if current_section != target_section:
                continue
            name, separator, _value = raw.partition("=")
            if separator and name.strip().casefold() == target_key:
                return index
        return None

    def _value_text(self, raw: str) -> str:
        """取出值部分并去掉行内注释，返回值文本。"""
        body = raw.rstrip("\r\n")
        _prefix, separator, rest = body.partition("=")
        if not separator:
            return ""
        return self._strip_comment(rest).strip()

    def _replace_value(self, raw: str, new_value: str) -> str:
        """只替换值部分，保留前缀空白、行内注释和换行符。"""
        body = raw.rstrip("\r\n")
        newline = raw[len(body):]
        prefix, separator, rest = body.partition("=")
        if not separator:
            return raw
        raw_value, comment = self._split_comment(rest)
        leading = raw_value[: len(raw_value) - len(raw_value.lstrip())]
        trailing = raw_value[len(raw_value.rstrip()):]
        if not trailing and comment:
            trailing = " "
        return f"{prefix}={leading}{new_value}{trailing}{comment}{newline}"

    def _strip_comment(self, text: str) -> str:
        """去掉行内注释，返回值部分。"""
        return self._split_comment(text)[0]

    def _split_comment(self, text: str) -> tuple[str, str]:
        """把值部分拆成“值”和“注释”两段，返回二元组。"""
        for index, character in enumerate(text):
            if character not in COMMENT_MARKS:
                continue
            if index == 0 or text[index - 1].isspace():
                return text[:index], text[index:]
        return text, ""

    def _format_value(self, value: ModifierScalar) -> str:
        """把数值转换为写入文本，返回字符串。"""
        if isinstance(value, bool):
            return "1" if value else "0"
        if isinstance(value, float):
            text = f"{value:.6f}".rstrip("0").rstrip(".")
            return text or "0"
        return str(value)

    def _missing_message(self, section: str, key: str) -> str:
        """生成找不到字段时的中文提示，返回文本。"""
        if section:
            return f"INI 的 [{section}] 节里没有键 {key}"
        return f"INI 文件里没有键 {key}"

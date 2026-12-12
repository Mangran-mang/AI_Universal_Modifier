"""按字段路径读写 JSON 存档，尽量保留原有缩进风格。"""

import json
import re
from collections.abc import Iterator
from typing import Any

from universal_modifier.domain.models.modifier import ModifierScalar

MAX_DOCUMENT_CHARS = 8 * 1024 * 1024
SCALAR_TYPES = (int, float, bool, str)


def _detect_indent(text: str) -> int:
    """从原文推断缩进空格数，返回整数。"""
    match = re.search(r"\n( +)\S", text)
    if match is None:
        return 2
    return max(1, min(len(match.group(1)), 8))


class JsonDocument:
    """在内存副本中修改 JSON 文档，渲染时输出完整文本。"""

    def __init__(self, text: str) -> None:
        """解析 JSON 文本并记录缩进风格，初始化后返回空。"""
        if len(text) > MAX_DOCUMENT_CHARS:
            raise ValueError("这个文件太大，超出可编辑上限")
        try:
            data = json.loads(text)
        except json.JSONDecodeError as error:
            raise ValueError(f"这个文件不是有效的 JSON：{error.msg}") from error
        if not isinstance(data, (dict, list)):
            raise ValueError("JSON 存档的顶层必须是对象或数组")
        self._data: Any = data
        self._indent = _detect_indent(text)
        self._newline = "\r\n" if "\r\n" in text else "\n"
        self._trailing_newline = text.endswith("\n")

    def read(self, selector: tuple[str, ...]) -> ModifierScalar:
        """按字段路径读取数值，字段缺失或不是标量时抛出值错误。"""
        value = self._navigate(selector)
        if not isinstance(value, SCALAR_TYPES):
            raise ValueError(f"{'.'.join(selector)} 不是可以直接修改的数值")
        return value

    def numeric_fields(self) -> Iterator[tuple[tuple[str, ...], int | float]]:
        """遍历 JSON 对象及数组内的数值字段。"""
        def walk(node: Any, path: tuple[str, ...]):
            if isinstance(node, dict):
                for key, value in node.items():
                    yield from walk(value, (*path, key))
            elif isinstance(node, list):
                for index, value in enumerate(node):
                    yield from walk(value, (*path, str(index)))
            elif type(node) in (int, float):
                yield path, node

        yield from walk(self._data, ())

    def write(self, selector: tuple[str, ...], value: ModifierScalar) -> None:
        """在内存副本中写入数值，写入后返回空。"""
        container = self._navigate(selector[:-1]) if len(selector) > 1 else self._data
        key = selector[-1]
        if isinstance(container, dict):
            if key not in container:
                raise ValueError(f"JSON 中没有字段 {key}")
            container[key] = value
            return
        if isinstance(container, list):
            index = self._list_index(container, key, selector)
            container[index] = value
            return
        raise ValueError(f"{'.'.join(selector)} 的上级不是对象或数组")

    def render(self) -> str:
        """把修改后的内容渲染成文本，返回字符串。"""
        text = json.dumps(self._data, ensure_ascii=False, indent=self._indent)
        text = text.replace("\n", self._newline)
        return text + self._newline if self._trailing_newline else text

    def _navigate(self, selector: tuple[str, ...]) -> Any:
        """按路径取到节点，路径不存在时抛出值错误。"""
        node: Any = self._data
        for depth, key in enumerate(selector):
            if isinstance(node, dict):
                if key not in node:
                    raise ValueError(f"JSON 中没有字段 {'.'.join(selector[: depth + 1])}")
                node = node[key]
                continue
            if isinstance(node, list):
                node = node[self._list_index(node, key, selector)]
                continue
            raise ValueError(f"{'.'.join(selector[:depth]) or '顶层'} 不是对象或数组")
        return node

    def _list_index(
        self,
        items: list[Any],
        key: str,
        selector: tuple[str, ...],
    ) -> int:
        """把下标文本转换为合法索引，越界时抛出值错误。"""
        if not key.isdigit():
            raise ValueError(f"{'.'.join(selector)} 需要数组下标")
        index = int(key)
        if index >= len(items):
            raise ValueError(f"{'.'.join(selector)} 的下标超出数组长度")
        return index

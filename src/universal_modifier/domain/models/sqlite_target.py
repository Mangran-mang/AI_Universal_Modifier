"""SQLite 存档的字段绑定与探测结果模型。"""

from dataclasses import dataclass
from pathlib import Path

from universal_modifier.domain.models.file_target import (
    ROOT_INSTALL,
    ROOT_KIND_NAMES,
)
from universal_modifier.domain.models.modifier import ModifierValueType

NUMERIC_TYPE_MARKERS = ("INT", "REAL", "FLOA", "DOUB", "DEC", "NUM")
TEXT_TYPE_MARKERS = ("CHAR", "CLOB", "TEXT")
BLOB_TYPE_MARKERS = ("BLOB", "NONE")


@dataclass(frozen=True, slots=True)
class SqliteFieldBinding:
    """把 SQLite 表里的一个字段绑定到界面输入项。

    key_column 用 ``rowid`` 表示按隐式行号定位，也可以填真实主键列名；
    key_value 必须唯一命中一行，命中多行时会被拒绝写入。
    """

    relative_path: str
    table: str
    column: str
    value_type: ModifierValueType
    key_column: str = "rowid"
    key_value: str = ""
    root: str = ROOT_INSTALL

    def validate(self) -> None:
        """校验绑定本身是否完整，非法时抛出值错误。"""
        path = self.relative_path.strip()
        if not path:
            raise ValueError("数据库文件路径不能为空")
        if path.startswith(("/", "\\")) or ".." in path.replace("\\", "/").split("/"):
            raise ValueError("数据库路径必须是所在目录内的相对路径")
        if self.root != ROOT_INSTALL and self.root not in ROOT_KIND_NAMES:
            raise ValueError(f"不支持的存档位置类别：{self.root}")
        if not self.table.strip():
            raise ValueError("必须指定表名")
        if not self.column.strip():
            raise ValueError("必须指定字段名")
        if not self.key_column.strip():
            raise ValueError("必须指定定位用的键字段")
        if not self.key_value.strip():
            raise ValueError("必须指定定位用的键值，否则不知道自己改的是哪一行")


@dataclass(frozen=True, slots=True)
class SqliteColumn:
    """描述一个表字段的名称、声明类型和主键信息。"""

    name: str
    declared_type: str
    not_null: bool = False
    primary_key: bool = False

    @property
    def is_blob(self) -> bool:
        """判断这个字段是否存放二进制数据，返回布尔值。"""
        upper = self.declared_type.upper()
        return any(marker in upper for marker in BLOB_TYPE_MARKERS)

    @property
    def editable(self) -> bool:
        """判断这个字段是否支持通用修改，返回布尔值。

        只有数值字段才算明确可改；文本字段可能只是键名或 UUID，
        交给调用方按需判断，不在这里算作可改。
        """
        if self.is_blob:
            return False
        upper = self.declared_type.upper()
        if any(marker in upper for marker in TEXT_TYPE_MARKERS):
            return False
        return any(marker in upper for marker in NUMERIC_TYPE_MARKERS)


@dataclass(frozen=True, slots=True)
class SqliteTableInfo:
    """描述一个表的行数和字段列表。"""

    name: str
    row_count: int
    columns: tuple[SqliteColumn, ...]

    @property
    def editable_columns(self) -> tuple[SqliteColumn, ...]:
        """返回明确的数值字段，数据元组。"""
        return tuple(item for item in self.columns if item.editable)

    @property
    def text_columns(self) -> tuple[SqliteColumn, ...]:
        """返回文本字段，数据元组。"""
        return tuple(
            item
            for item in self.columns
            if not item.is_blob and item not in self.editable_columns
        )

    @property
    def blob_columns(self) -> tuple[SqliteColumn, ...]:
        """返回二进制字段，数据元组。"""
        return tuple(item for item in self.columns if item.is_blob)


@dataclass(frozen=True, slots=True)
class SqliteDatabaseInfo:
    """汇总一个数据库的探测结果。"""

    path: Path
    is_sqlite: bool
    tables: tuple[SqliteTableInfo, ...] = ()
    message: str = ""

    @property
    def editable(self) -> bool:
        """判断这个数据库是否有明确的数值字段，返回布尔值。"""
        return self.is_sqlite and any(
            table.editable_columns for table in self.tables
        )

    @property
    def blob_only(self) -> bool:
        """判断这个数据库是否只存放二进制数据，返回布尔值。"""
        if not self.is_sqlite or not self.tables:
            return False
        return all(
            not table.editable_columns
            and len(table.blob_columns) > 0
            for table in self.tables
        )

"""描述「把资源容器里的某个文本片段换掉」这类修改。"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class AssetRulePatch:
    """一条针对资源容器内文本片段的替换规则。

    只描述「换成什么」，不关心怎么打包；具体打包由编解码器负责。
    原文片段必须唯一命中，命中零次或多次都会拒绝，避免改错地方。
    """

    container: str
    entry: str
    original_fragment: str
    replacement: str

    def validate(self) -> None:
        """校验规则本身是否完整，非法时抛出值错误。"""
        if not self.container.strip():
            raise ValueError("资源容器路径不能为空")
        if self.container.startswith(("/", "\\")) or ".." in self.container.replace(
            "\\", "/"
        ).split("/"):
            raise ValueError("资源容器路径必须是游戏目录内的相对路径")
        if not self.entry.strip():
            raise ValueError("容器内条目路径不能为空")
        if not self.original_fragment:
            raise ValueError("原文片段不能为空，否则无法确认改的是哪一处")
        if self.original_fragment == self.replacement:
            raise ValueError("替换内容与原文相同，没有必要修改")


@dataclass(frozen=True, slots=True)
class AssetPatchResult:
    """保存一次资源修改的结果。"""

    success: bool
    message: str
    container_path: str = ""
    backup_path: str = ""
    digest_before: str = ""
    digest_after: str = ""

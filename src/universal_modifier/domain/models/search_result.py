"""联网检索返回的一条结果。"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SearchResult:
    """保存一条检索结果的标题、链接和摘要。"""

    title: str
    url: str
    snippet: str = ""

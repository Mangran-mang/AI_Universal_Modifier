"""定义联网检索的端口。"""

from typing import Protocol

from universal_modifier.domain.models.search_result import SearchResult


class WebSearchProvider(Protocol):
    """约定一个检索后端的能力。"""

    key: str
    label: str

    def search(self, query: str, limit: int = 5) -> tuple[SearchResult, ...]:
        """按关键词检索，返回结果元组。"""
        ...

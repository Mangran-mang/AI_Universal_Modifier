"""用 DuckDuckGo 的轻量检索页获取公开资料，不需要 API Key。

只做只读的网络检索，不发送任何本地文件或游戏数据。
"""

import html as html_module
import re
import urllib.error
import urllib.parse
import urllib.request

from universal_modifier.domain.models.search_result import SearchResult

SEARCH_ENDPOINT = "https://html.duckduckgo.com/html/"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)
TIMEOUT_SECONDS = 12
MAX_QUERY_LENGTH = 200

_RESULT_PATTERN = re.compile(
    r'<a[^>]+class="[^"]*result__a[^"]*"[^>]+href="(?P<url>[^"]+)"[^>]*>(?P<title>.*?)</a>',
    re.DOTALL,
)
_SNIPPET_PATTERN = re.compile(
    r'<a[^>]+class="[^"]*result__snippet[^"]*"[^>]*>(?P<snippet>.*?)</a>',
    re.DOTALL,
)
_TAG_PATTERN = re.compile(r"<[^>]+>")


class DuckDuckGoSearch:
    """免密钥的公开资料检索后端。"""

    key = "duckduckgo"
    label = "DuckDuckGo"

    def search(self, query: str, limit: int = 5) -> tuple[SearchResult, ...]:
        """按关键词检索，返回结果元组。"""
        text = query.strip()[:MAX_QUERY_LENGTH]
        if not text:
            raise ValueError("检索关键词不能为空")
        url = f"{SEARCH_ENDPOINT}?q={urllib.parse.quote(text)}"
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                body = response.read().decode("utf-8", errors="replace")
        except urllib.error.URLError as error:
            raise ValueError(f"连不上检索服务：{error.reason}") from None
        except TimeoutError:
            raise ValueError("检索超时，请稍后再试") from None
        return self._parse(body, max(1, min(limit, 8)))

    @staticmethod
    def _parse(body: str, limit: int) -> tuple[SearchResult, ...]:
        """从检索页里提取结果，返回元组。"""
        titles = list(_RESULT_PATTERN.finditer(body))
        snippets = list(_SNIPPET_PATTERN.finditer(body))
        results: list[SearchResult] = []
        for index, match in enumerate(titles[:limit]):
            snippet = ""
            if index < len(snippets):
                snippet = _clean(snippets[index].group("snippet"))
            results.append(
                SearchResult(
                    title=_clean(match.group("title")),
                    url=_unwrap(match.group("url")),
                    snippet=snippet,
                )
            )
        return tuple(results)


def _clean(fragment: str) -> str:
    """去掉 HTML 标签并还原实体，返回纯文本。"""
    return html_module.unescape(_TAG_PATTERN.sub("", fragment)).strip()


def _unwrap(raw: str) -> str:
    """把 DuckDuckGo 的跳转链接还原成真实地址，返回链接。"""
    text = html_module.unescape(raw)
    if "uddg=" not in text:
        return text
    query = urllib.parse.urlparse(text).query
    target = urllib.parse.parse_qs(query).get("uddg")
    return target[0] if target else text

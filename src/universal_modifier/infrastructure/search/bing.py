"""用 Bing 搜索结果页获取公开资料，不需要 API Key。

选择 cn.bing.com 作为默认入口：国内网络可达性明显好于 DuckDuckGo。
只做只读检索，不发送任何本地数据。
"""

import html as html_module
import re
import urllib.error
import urllib.parse
import urllib.request

from universal_modifier.domain.models.search_result import SearchResult

SEARCH_ENDPOINT = "https://cn.bing.com/search"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)
TIMEOUT_SECONDS = 12
MAX_QUERY_LENGTH = 200

_BLOCK_PATTERN = re.compile(r'<li class="b_algo".*?</li>', re.DOTALL)
_LINK_PATTERN = re.compile(
    r"<h2[^>]*>\s*<a[^>]+href=\"(?P<url>https?://[^\"]+)\"[^>]*>(?P<title>.*?)</a>",
    re.DOTALL,
)
_SNIPPET_PATTERN = re.compile(r"<p[^>]*>(?P<snippet>.*?)</p>", re.DOTALL)
_TAG_PATTERN = re.compile(r"<[^>]+>")


class BingSearch:
    """免密钥的 Bing 检索后端。"""

    key = "bing"
    label = "Bing"

    def search(self, query: str, limit: int = 5) -> tuple[SearchResult, ...]:
        """按关键词检索，返回结果元组。"""
        text = query.strip()[:MAX_QUERY_LENGTH]
        if not text:
            raise ValueError("检索关键词不能为空")
        params = urllib.parse.urlencode({"q": text, "count": max(1, min(limit, 8))})
        request = urllib.request.Request(
            f"{SEARCH_ENDPOINT}?{params}",
            headers={"User-Agent": USER_AGENT, "Accept-Language": "zh-CN,zh;q=0.9"},
        )
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                body = response.read().decode("utf-8", errors="replace")
        except urllib.error.URLError as error:
            raise ValueError(f"连不上 Bing：{error.reason}") from None
        except TimeoutError:
            raise ValueError("Bing 检索超时") from None
        return self._parse(body, max(1, min(limit, 8)))

    @staticmethod
    def _parse(body: str, limit: int) -> tuple[SearchResult, ...]:
        """从结果页里提取条目，返回结果元组。"""
        results: list[SearchResult] = []
        for block in _BLOCK_PATTERN.findall(body):
            link = _LINK_PATTERN.search(block)
            if link is None:
                continue
            snippet = _SNIPPET_PATTERN.search(link.end() and block)
            results.append(
                SearchResult(
                    title=_clean(link.group("title")),
                    url=html_module.unescape(link.group("url")),
                    snippet=_clean(snippet.group("snippet")) if snippet else "",
                )
            )
            if len(results) >= limit:
                break
        return tuple(results)


def _clean(fragment: str) -> str:
    """去掉 HTML 标签并还原实体，返回纯文本。"""
    return html_module.unescape(_TAG_PATTERN.sub("", fragment)).strip()

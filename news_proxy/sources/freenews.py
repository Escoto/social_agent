import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from ..contracts import Article, NewsError, NewsQuery, NewsSettings


MCP_URL = "https://freenewsapi.ai/mcp"
TOKEN_NAMES = ("FREENEWS_API_KEY", "FREENEWS_API_TOKEN")


class FreeNewsSource:
    def __init__(self, settings: NewsSettings) -> None:
        self._api_key = settings.get(*TOKEN_NAMES)
        self._token_names = " or ".join(dict.fromkeys(
            settings.environment_aliases.get(name, name) for name in TOKEN_NAMES
        ))
        if not self._api_key:
            raise NewsError(f"Set {self._token_names} in the environment.")

    def search(self, query: NewsQuery) -> list[Article]:
        arguments = {
            "q": query.text,
            "lang": query.language,
            "sort": "relevance" if query.text else "date",
            "size": min(query.limit, 50),
        }
        if query.topic:
            arguments["topic"] = query.topic
        if query.lookback_days == 7:
            arguments["date"] = "7d"
        else:
            arguments["from"] = f"now-{query.lookback_days}d"

        # The provider documents sessionless calls to this MCP tool.
        request = Request(
            MCP_URL,
            data=json.dumps({
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "news_get_search", "arguments": arguments},
            }).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=20) as response:
                envelope = json.load(response)
        except HTTPError as exc:
            advice = {
                401: f"Check {self._token_names}.",
                403: "Check whether your API key has access.",
                429: "Try again after the rate limit resets.",
            }.get(exc.code, "Try again later.")
            raise NewsError(f"Free News API returned HTTP {exc.code}. {advice}") from None
        except (URLError, TimeoutError) as exc:
            raise NewsError("Could not reach Free News API.") from exc
        except ValueError as exc:
            raise NewsError("Free News API did not return valid JSON.") from exc

        articles = []
        for item in _extract_results(envelope):
            if not isinstance(item, dict):
                continue
            title = item.get("title")
            url = item.get("url")
            if not isinstance(title, str) or not isinstance(url, str):
                continue
            published_at = item.get("published_at")
            articles.append(Article(
                title=title,
                url=url,
                summary=str(item.get("description") or ""),
                publisher=str(item.get("sitename") or ""),
                published_at=published_at if isinstance(published_at, str) else None,
            ))
        return articles


def _extract_results(envelope: object) -> list:
    result = envelope.get("result") if isinstance(envelope, dict) else None
    if not isinstance(result, dict) or result.get("isError"):
        raise NewsError("Free News API MCP could not run the news search.")

    payload = result.get("structuredContent")
    if payload is None:
        # MCP servers can also return the JSON payload in a text content block.
        for block in result.get("content") or []:
            if not isinstance(block, dict) or block.get("type") != "text":
                continue
            try:
                payload = json.loads(block.get("text", ""))
            except (TypeError, ValueError):
                continue
            if isinstance(payload, dict):
                break

    # Endpoint tools place the REST response under "data".
    if isinstance(payload, dict) and isinstance(payload.get("data"), dict):
        payload = payload["data"]
    articles = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(articles, list):
        raise NewsError("Free News API returned an unexpected article list.")
    return articles

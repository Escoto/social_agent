"""Select and prepare candidates for this publisher."""

import json
from urllib.parse import urlsplit

from dotenv import dotenv_values

from news_proxy import NewsProxy, NewsQuery, NewsSettings

from ._config import ENV_FILE


DEFAULT_QUERY = "AI"
FREENEWS_TOKEN_ENV = "X_POSTING_FREENEWS_API_TOKEN"


class NoUsableArticles(RuntimeError):
    """The search returned no articles that the publisher can use."""


def get_top_ai_story() -> str:
    """Return recent news candidates as a JSON string for the console and drafter."""
    settings = NewsSettings(
        dotenv_values(ENV_FILE),
        environment_aliases={
            "FREENEWS_API_KEY": FREENEWS_TOKEN_ENV,
            "FREENEWS_API_TOKEN": FREENEWS_TOKEN_ENV,
        },
    )
    query = settings.get("NEWS_QUERY", "FREENEWS_QUERY") or DEFAULT_QUERY
    candidates = NewsProxy(settings=settings).search(
        NewsQuery(text=query, topic="technology", language="en", lookback_days=7, limit=12)
    )
    articles = []
    for candidate in candidates:
        title = candidate.title.strip()
        url = candidate.url
        if not title:
            continue
        try:
            link = urlsplit(url)
        except ValueError:
            continue
        if (
            link.scheme not in {"https", "http"}
            or not link.hostname
            or link.username is not None
            or any(char.isspace() or ord(char) < 32 for char in url)
        ):
            continue
        articles.append({
            "source_number": len(articles) + 1,
            "title": title[:300],
            "summary": candidate.summary[:600],
            "publisher": candidate.publisher or link.hostname,
            "published_at": candidate.published_at,
            "url": url,
        })

    if not articles:
        raise NoUsableArticles(
            "The configured news sources returned no usable stories. Try adjusting NEWS_QUERY."
        )
    return json.dumps(articles, ensure_ascii=False, indent=2)

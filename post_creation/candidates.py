"""Select and prepare candidates for this publisher."""

import json
import os
from urllib.parse import urlsplit

from dotenv import dotenv_values

from news_proxy import Article, NewsProxy, NewsQuery, NewsSettings
from provider_profiles import load_profile

from ._config import ENV_FILE


DEFAULT_QUERY = "AI"
_NEWS_OPTIONS = ("NEWS_QUERY", "FREENEWS_QUERY", "NEWS_SOURCES")


class NoUsableArticles(RuntimeError):
    """The search returned no articles that the publisher can use."""


def news_settings() -> NewsSettings:
    token = load_profile("NEWSAPI", "TOKEN")["TOKEN"]
    local = dotenv_values(ENV_FILE)
    return NewsSettings(
        values={**{name: local.get(name) for name in _NEWS_OPTIONS}, "FREENEWS_API_TOKEN": token},
        environment={name: os.getenv(name, "") for name in _NEWS_OPTIONS},
    )


def default_news_query(settings: NewsSettings) -> str:
    return settings.get("NEWS_QUERY", "FREENEWS_QUERY") or DEFAULT_QUERY


def search_candidates(settings: NewsSettings, query: str) -> list[Article]:
    """Search with the publisher's news settings and return usable articles."""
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
        articles.append(Article(
            title=title[:300],
            summary=candidate.summary[:600],
            publisher=candidate.publisher or link.hostname,
            published_at=candidate.published_at,
            url=url,
        ))
    return articles


def serialize_candidates(articles: list[Article]) -> str:
    return json.dumps([
        {
            "source_number": number,
            "title": article.title,
            "summary": article.summary,
            "publisher": article.publisher,
            "published_at": article.published_at,
            "url": article.url,
        }
        for number, article in enumerate(articles, start=1)
    ], ensure_ascii=False, indent=2)


def get_top_ai_story() -> str:
    """Return recent news candidates as a JSON string for the console and drafter."""
    settings = news_settings()
    articles = search_candidates(settings, default_news_query(settings))
    if not articles:
        raise NoUsableArticles(
            "The configured news sources returned no usable stories. Try adjusting NEWS_QUERY."
        )
    return serialize_candidates(articles)

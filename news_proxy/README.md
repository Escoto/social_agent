# News Proxy

A standard-library Python package for fetching articles from one or more sources through the same interface.

![News proxy architecture](../diagrams/news_proxy_architecture.svg)

## Fetch articles

```python
from news_proxy import NewsProxy, NewsQuery

articles = NewsProxy("freenews").search(
    NewsQuery(text="AI", topic="technology", language="en", lookback_days=7, limit=12)
)
```

Each source adapts the query to its own API and returns `Article` records with a title, original URL, summary, publisher, and publication timestamp when available. With several sources, the proxy takes turns pulling from each ranked list, skips duplicate URLs (ignoring fragments), and applies the overall result limit. A source error names the source and stops the search so callers can tell that the configured batch was incomplete.

The news publisher owns the query and editorial choices, including candidate preparation, drafting, hashtag repair, X approval, and history. The library only fetches and combines articles.

## Add a source

1. Implement `NewsSource.search(query)` in a new adapter under `sources/`. Return ranked `Article` records and raise `NewsError` on provider errors.
2. Register a factory that takes `NewsSettings` in [proxy.py](proxy.py), or pass it as `NewsProxy(..., factories={"example": create_source})`.
3. Configure one name to switch sources or comma-separated names to combine them. For example, `NEWS_SOURCES=freenews,example` would combine Free News API and a source registered as `example`.

Free News API is the only built-in source. Library callers can use `FREENEWS_API_KEY` or `FREENEWS_API_TOKEN` in the environment or in explicit settings. A caller can use `NewsSettings.environment_aliases` to map either setting name to a different environment variable. Social Posting supplies the token from `[NEWSAPI]` in the [provider profile](../README.md#provider-profile).

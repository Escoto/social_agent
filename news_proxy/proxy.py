from collections.abc import Callable, Mapping
from itertools import zip_longest

from .contracts import Article, NewsError, NewsQuery, NewsSettings, NewsSource
from .sources.freenews import FreeNewsSource


SourceFactory = Callable[[NewsSettings], NewsSource]


class NewsProxy:
    """Search one or more registered sources and merge their articles."""

    def __init__(
        self,
        sources: str | None = None,
        *,
        settings: NewsSettings | None = None,
        factories: Mapping[str, SourceFactory] | None = None,
    ) -> None:
        settings = NewsSettings() if settings is None else settings
        available: dict[str, SourceFactory] = {"freenews": FreeNewsSource}
        if factories:
            available.update(factories)
        if sources is None:
            sources = settings.get("NEWS_SOURCES") or "freenews"
        names = list(dict.fromkeys(name.strip().lower() for name in sources.split(",") if name.strip()))
        if not names:
            raise NewsError("NEWS_SOURCES must name at least one source.")
        for name in names:
            if name not in available:
                choices = ", ".join(sorted(available))
                raise NewsError(f"Unknown news source {name!r}. Available sources: {choices}.")
        self._sources = [(name, available[name](settings)) for name in names]

    def search(self, query: NewsQuery) -> list[Article]:
        if query.limit < 1 or query.lookback_days < 1:
            raise NewsError("The news limit and lookback must both be positive.")
        batches = []
        for name, source in self._sources:
            try:
                batches.append(source.search(query))
            except NewsError as exc:
                raise NewsError(f"News source {name!r} failed. {exc}") from exc

        # Alternate between sources while preserving each source's result order.
        articles: list[Article] = []
        seen_urls: set[str] = set()
        for group in zip_longest(*batches):
            for article in group:
                if article is None:
                    continue
                key = article.url.split("#", 1)[0]
                if key in seen_urls:
                    continue
                seen_urls.add(key)
                articles.append(article)
                if len(articles) == query.limit:
                    return articles
        return articles

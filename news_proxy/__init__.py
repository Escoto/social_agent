"""Provider-independent news fetching."""

from .contracts import Article, NewsError, NewsQuery, NewsSettings, NewsSource
from .proxy import NewsProxy

__all__ = ["Article", "NewsError", "NewsProxy", "NewsQuery", "NewsSettings", "NewsSource"]

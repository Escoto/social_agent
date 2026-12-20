import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol


class NewsError(RuntimeError):
    """A configured news source could not complete its search."""


@dataclass(frozen=True)
class Article:
    title: str
    url: str
    summary: str = ""
    publisher: str = ""
    published_at: str | None = None


@dataclass(frozen=True)
class NewsQuery:
    text: str
    topic: str = ""
    language: str = "en"
    lookback_days: int = 7
    limit: int = 12


@dataclass(frozen=True)
class NewsSettings:
    values: Mapping[str, str | None] = field(default_factory=dict, repr=False)
    environment: Mapping[str, str] = field(default_factory=lambda: os.environ, repr=False)
    environment_aliases: Mapping[str, str] = field(default_factory=dict)

    def get(self, *names: str) -> str | None:
        """Check all environment aliases before checking file settings."""
        for name in names:
            key = self.environment_aliases.get(name, name)
            if (value := self.environment.get(key)) and value.strip():
                return value.strip()
        for name in names:
            # Explicit environment aliases take their value only from that environment variable.
            if name not in self.environment_aliases and (value := self.values.get(name)) and value.strip():
                return value.strip()
        return None


class NewsSource(Protocol):
    def search(self, query: NewsQuery) -> list[Article]:
        """Return articles in the source's preferred order."""
        ...

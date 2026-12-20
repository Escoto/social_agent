from dataclasses import dataclass
from enum import Enum
from typing import Protocol


class SocialError(RuntimeError):
    """The proxy or adapter cannot start a publication request."""


class PublishStatus(Enum):
    PUBLISHED = "published"
    REJECTED = "rejected"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class PublishRequest:
    text: str


@dataclass(frozen=True)
class PublishResult:
    status: PublishStatus
    post_id: str | None = None
    message: str = ""
    interrupted: bool = False


class SocialPlatform(Protocol):
    account_id: str | None

    def publish(self, request: PublishRequest) -> PublishResult:
        """Send one post and report the result."""
        ...

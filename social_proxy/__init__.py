"""Publish through a common social network interface."""

from .contracts import PublishRequest, PublishResult, PublishStatus, SocialError, SocialPlatform
from .proxy import SocialProxy

__all__ = [
    "PublishRequest",
    "PublishResult",
    "PublishStatus",
    "SocialError",
    "SocialPlatform",
    "SocialProxy",
]

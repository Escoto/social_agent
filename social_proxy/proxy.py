import os
from collections.abc import Callable, Mapping

from .contracts import PublishRequest, PublishResult, SocialError, SocialPlatform
from .platforms.linkedin import LinkedInPlatform
from .platforms.x import XPlatform


PlatformFactory = Callable[[Mapping[str, str]], SocialPlatform]


class SocialProxy:
    """Select one registered social network."""

    def __init__(
        self,
        network: str = "x",
        *,
        environment: Mapping[str, str] | None = None,
        factories: Mapping[str, PlatformFactory] | None = None,
    ) -> None:
        available: dict[str, PlatformFactory] = {"x": XPlatform, "linkedin": LinkedInPlatform}
        if factories:
            available.update(factories)
        name = network.strip().lower()
        if name not in available:
            choices = ", ".join(sorted(available))
            raise SocialError(f"Unknown social network {name!r}. Available networks: {choices}.")
        self._platform = available[name](os.environ if environment is None else environment)

    @property
    def account_id(self) -> str | None:
        return self._platform.account_id

    def publish(self, request: PublishRequest) -> PublishResult:
        return self._platform.publish(request)

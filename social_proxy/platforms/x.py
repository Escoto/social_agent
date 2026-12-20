from collections.abc import Mapping

import tweepy
from requests.exceptions import RequestException

from ..contracts import PublishRequest, PublishResult, PublishStatus, SocialError


_CREDENTIALS = ("consumer_key", "consumer_secret", "access_token", "access_token_secret")
_UNKNOWN_MESSAGE = "X may have accepted the post. Check the X account before you try again."


class XPlatform:
    """Send text to X with OAuth 1.0a user authentication."""

    def __init__(self, environment: Mapping[str, str]) -> None:
        self.account_id = environment.get("X_POSTING_ACCOUNT_ID", "").strip() or None
        if self.account_id is not None and not (
            self.account_id.isascii() and self.account_id.isdecimal()
        ):
            raise SocialError("X_POSTING_ACCOUNT_ID must be a numeric X user ID.")
        credentials = {
            field: environment.get(f"X_POSTING_{field.upper()}", "").strip()
            for field in _CREDENTIALS
        }
        missing = [f"X_POSTING_{field.upper()}" for field, value in credentials.items() if not value]
        if missing:
            raise SocialError(f"Missing X credentials in the environment: {', '.join(missing)}.")
        self._client = tweepy.Client(**credentials, return_type=dict)

    def publish(self, request: PublishRequest) -> PublishResult:
        try:
            response = self._client.create_tweet(text=request.text)
        except tweepy.HTTPException as exc:
            status = exc.response.status_code
            if status == 402:
                return PublishResult(
                    PublishStatus.REJECTED,
                    message="X rejected the post (HTTP 402). Check the API credit balance for "
                    "this app at https://console.x.com/ before you try again.",
                )
            if 400 <= status < 500 and status != 408:
                return PublishResult(
                    PublishStatus.REJECTED, message=f"X rejected the post (HTTP {status})."
                )
            return PublishResult(PublishStatus.UNKNOWN, message=f"HTTP {status}. {_UNKNOWN_MESSAGE}")
        except KeyboardInterrupt:
            return PublishResult(PublishStatus.UNKNOWN, message=_UNKNOWN_MESSAGE, interrupted=True)
        except (tweepy.TweepyException, RequestException):
            return PublishResult(PublishStatus.UNKNOWN, message=_UNKNOWN_MESSAGE)
        except (AttributeError, TypeError, ValueError):
            # Tweepy can raise these errors when it reads a malformed error response.
            return PublishResult(PublishStatus.UNKNOWN, message=_UNKNOWN_MESSAGE)

        data = response.get("data") if isinstance(response, dict) else None
        post_id = data.get("id") if isinstance(data, dict) else None
        if isinstance(post_id, str) and post_id.isascii() and post_id.isdecimal():
            return PublishResult(PublishStatus.PUBLISHED, post_id=post_id)
        return PublishResult(PublishStatus.UNKNOWN, message=_UNKNOWN_MESSAGE)

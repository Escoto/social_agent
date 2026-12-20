import re
from collections.abc import Mapping

import requests

from ..contracts import PublishRequest, PublishResult, PublishStatus, SocialError


_POSTS_URL = "https://api.linkedin.com/rest/posts"
_API_VERSION = "202611"
_POST_ID = re.compile(r"urn:li:(?:share|ugcPost):[0-9]+")
_PERSON_URN = re.compile(r"urn:li:person:[A-Za-z0-9_-]+")
_PLAIN_TEXT_ESCAPES = str.maketrans({char: "\\" + char for char in r"|{}@[]()<>#\*_~"})
_UNKNOWN = "LinkedIn may have accepted the post. Check the LinkedIn profile before you try again."


class LinkedInPlatform:
    """Send text to the authenticated member's LinkedIn profile."""

    def __init__(self, environment: Mapping[str, str]) -> None:
        token = environment.get("LINKEDIN_POSTING_ACCESS_TOKEN", "").strip()
        author = environment.get("LINKEDIN_POSTING_AUTHOR_URN", "").strip()
        version = environment.get("LINKEDIN_POSTING_API_VERSION", _API_VERSION).strip()
        if not token:
            raise SocialError("Set LINKEDIN_POSTING_ACCESS_TOKEN to a LinkedIn member access token.")
        if not token.isascii() or not token.isprintable() or any(ch.isspace() for ch in token):
            raise SocialError("LINKEDIN_POSTING_ACCESS_TOKEN is not a valid bearer token.")
        if not _PERSON_URN.fullmatch(author):
            raise SocialError("Set LINKEDIN_POSTING_AUTHOR_URN to a LinkedIn person URN.")
        if not re.fullmatch(r"[0-9]{4}(?:0[1-9]|1[0-2])", version):
            raise SocialError("Use YYYYMM for LINKEDIN_POSTING_API_VERSION.")
        self.account_id: str | None = author
        self._headers = {
            "Authorization": f"Bearer {token}",
            "LinkedIn-Version": version,
            "X-Restli-Protocol-Version": "2.0.0",
        }

    def publish(self, request: PublishRequest) -> PublishResult:
        try:
            response = requests.post(
                _POSTS_URL,
                headers=self._headers,
                json={
                    "author": self.account_id,
                    "commentary": request.text.translate(_PLAIN_TEXT_ESCAPES),
                    "visibility": "PUBLIC",
                    "distribution": {
                        "feedDistribution": "MAIN_FEED",
                        "targetEntities": [],
                        "thirdPartyDistributionChannels": [],
                    },
                    "lifecycleState": "PUBLISHED",
                    "isReshareDisabledByAuthor": False,
                },
                timeout=(5, 30),
                allow_redirects=False,
            )
        except KeyboardInterrupt:
            return PublishResult(PublishStatus.UNKNOWN, message=_UNKNOWN, interrupted=True)
        except requests.RequestException:
            return PublishResult(PublishStatus.UNKNOWN, message=_UNKNOWN)

        status = response.status_code
        if status == 201:
            post_id = response.headers.get("x-restli-id", "")
            if _POST_ID.fullmatch(post_id):
                return PublishResult(PublishStatus.PUBLISHED, post_id=post_id)
        if 400 <= status < 500 and status != 408:
            advice = {
                401: " Renew the member access token before you try again.",
                403: " Check the member permission and author URN.",
            }.get(status, "")
            return PublishResult(
                PublishStatus.REJECTED, message=f"LinkedIn rejected the post (HTTP {status}).{advice}"
            )
        return PublishResult(PublishStatus.UNKNOWN, message=f"HTTP {status}. {_UNKNOWN}")

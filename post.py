from post_history import (
    clear_pending_post,
    contains_link,
    has_confirmed_post,
    load_recent_posts,
    lock_publish,
    record_published_post,
    reserve_post,
    was_posted,
)
from provider_profiles import load_profile
from social_proxy import PublishRequest, PublishResult, PublishStatus, SocialError, SocialProxy


_PUBLISH_PROFILES = {
    "x": (
        "X_PROFILE", ("CONSUMER_KEY", "CONSUMER_SECRET", "ACCESS_TOKEN", "ACCESS_TOKEN_SECRET"), ("ACCOUNT_ID",),
    ),
    "linkedin": ("LINKEDIN_PROFILE", ("ACCESS_TOKEN", "AUTHOR_URN"), ("API_VERSION",)),
}


class PublishHistoryError(RuntimeError):
    """A network accepted the post, but the history update failed."""


def publish_approved_post(
    text: str, *, network: str, source_url: str | None = None
) -> PublishResult | None:
    """Send approved text once. Return None if the post is already in history."""
    if network == "x" and contains_link(text):
        raise RuntimeError("X publishing is text only. Remove the link from the post text.")
    with lock_publish():
        return _publish_post(text, network, source_url)


def _publish_post(text: str, network: str, source_url: str | None) -> PublishResult | None:
    if network not in _PUBLISH_PROFILES:
        raise SocialError("Select X or LinkedIn to publish.")
    section, required, optional = _PUBLISH_PROFILES[network]
    proxy = SocialProxy(network, settings=load_profile(section, *required, optional=optional))
    destination = {"network": network, "account_id": proxy.account_id}
    if was_posted(text, load_recent_posts(**destination)) or has_confirmed_post(text=text, **destination):
        return None

    reserve_post(network, text, source_url, proxy.account_id)
    result = proxy.publish(PublishRequest(text=text))
    if result.status is PublishStatus.REJECTED:
        clear_pending_post(network)
    if result.status is not PublishStatus.PUBLISHED:
        return result

    try:
        record_published_post(text, source_url=source_url, post_id=result.post_id, **destination)
        clear_pending_post(network)
    except (OSError, RuntimeError) as exc:
        raise PublishHistoryError(
            f"The network accepted the post (ID {result.post_id}). Could not complete the local history update. "
            "Check the account and resolve the pending post before you try again."
        ) from exc
    return result


def post(text: str, *, source_url: str | None = None) -> None:
    result = publish_approved_post(text, network="x", source_url=source_url)
    if result is None:
        print("Skipped. This post is already in X history.")
        return
    if result.status is not PublishStatus.PUBLISHED:
        raise RuntimeError(result.message)
    print(f"Posted to X:\n{text}\n")

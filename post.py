from post_history import (
    clear_pending_x_post,
    contains_link,
    has_confirmed_x_post,
    load_recent_posts,
    lock_x_publish,
    record_published_post,
    reserve_x_post,
    was_posted,
)
from social_proxy import PublishRequest, PublishResult, PublishStatus, SocialProxy


class PublishHistoryError(RuntimeError):
    """X accepted the post, but the history write failed."""


def publish_approved_x_post(text: str, *, source_url: str | None = None) -> PublishResult | None:
    """Send approved text once. Return None if the post is already in history."""
    if contains_link(text):
        raise RuntimeError("X publishing is text only. Remove the link from the post text.")
    with lock_x_publish():
        return _publish_x_post(text, source_url)


def _publish_x_post(text: str, source_url: str | None) -> PublishResult | None:
    reserve_x_post(text, source_url)
    try:
        duplicate = was_posted(text, load_recent_posts()) or has_confirmed_x_post(text=text)
        proxy = None if duplicate else SocialProxy("x")
    except (RuntimeError, KeyboardInterrupt):
        clear_pending_x_post()
        raise
    if proxy is None:
        clear_pending_x_post()
        return None

    result = proxy.publish(PublishRequest(text=text))
    if result.status is PublishStatus.REJECTED:
        clear_pending_x_post()
    if result.status is not PublishStatus.PUBLISHED:
        return result

    try:
        record_published_post(text, source_url=source_url, post_id=result.post_id)
        clear_pending_x_post()
    except (OSError, RuntimeError) as exc:
        raise PublishHistoryError(
            f"X accepted the post (ID {result.post_id}). Could not complete the local history update. "
            "Check the X account and resolve the pending post before you try again."
        ) from exc
    return result


def post(text: str, *, source_url: str | None = None) -> None:
    result = publish_approved_x_post(text, source_url=source_url)
    if result is None:
        print("Skipped. This post is already in X history.")
        return
    if result.status is not PublishStatus.PUBLISHED:
        raise RuntimeError(result.message)
    print(f"Posted to X:\n{text}\n")

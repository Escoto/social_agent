from post_history import contains_link, load_recent_posts, record_published_post, was_posted
from social_proxy import PublishRequest, PublishStatus, SocialProxy


class PublishHistoryError(RuntimeError):
    """X accepted the post, but the history write failed."""


def post(text: str, *, source_url: str | None = None) -> None:
    if contains_link(text):
        raise RuntimeError("X publishing is text only. Remove the link from the post text.")
    if was_posted(text, load_recent_posts()):
        print("Skipped. This post is already in the recent history.")
        return

    result = SocialProxy("x").publish(PublishRequest(text=text))
    if result.status is not PublishStatus.PUBLISHED:
        raise RuntimeError(result.message)

    try:
        record_published_post(text, source_url=source_url)
    except (OSError, RuntimeError) as exc:
        raise PublishHistoryError(
            f"X accepted the post (ID {result.post_id}). Could not write to log.jsonl. "
            "Check the X account and the log before you run the command again."
        ) from exc
    print(f"Posted to X:\n{text}\n")

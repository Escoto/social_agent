import sys
from typing import TYPE_CHECKING

from post import PublishHistoryError, publish_approved_x_post
from post_history import PendingXPostError
from social_proxy import PublishStatus
from .networks import NETWORKS

if TYPE_CHECKING:
    from .graph import DraftPreview


def _display_source_text(text: str) -> str:
    return "".join(char if char.isprintable() else ascii(char)[1:-1] for char in text)


def show_draft(number: int, draft: "DraftPreview") -> None:
    print(f"Network: {NETWORKS[draft.network].name}")
    print(f"Draft {number} ({draft.article_id})\n")
    print(f"Actual Note:\n{_display_source_text(draft.article.title)}")
    summary_key = " ".join(draft.article.summary.split()).casefold()
    title_key = " ".join(draft.article.title.split()).casefold()
    if summary_key and summary_key != title_key:
        print(_display_source_text(draft.article.summary))
    print(f"\nSource:\n{_display_source_text(draft.article.url)}\n")
    if draft.text is not None:
        print(f"Preview:\n{draft.text}\n")
    print(f"Validation: {draft.status.capitalize()}")
    if draft.reason:
        print(draft.reason)
    print()


def _approve_draft() -> bool:
    return input("Publish this exact draft to X? [y/N] ").strip().lower() in {"y", "yes"}


def _send_approved_draft(text: str, source_url: str) -> tuple[bool, bool]:
    """Report one send and return whether it failed and whether to stop the batch."""
    try:
        result = publish_approved_x_post(text, source_url=source_url)
    except (PublishHistoryError, PendingXPostError) as exc:
        print(exc, file=sys.stderr)
        return True, True
    except RuntimeError as exc:
        print(f"Publish failed. {exc}", file=sys.stderr)
        return True, True

    if result is None:
        print("Skipped. This post is already in X history.")
        return False, False
    if result.status is PublishStatus.PUBLISHED:
        print(f"Posted to X (ID {result.post_id}).")
        return False, False
    if result.status is PublishStatus.UNKNOWN:
        print(f"X publish outcome is unknown. {result.message}", file=sys.stderr)
        return True, True
    print(result.message, file=sys.stderr)
    return True, False


def review_and_publish(drafts: "tuple[DraftPreview, ...]") -> int:
    failed = False
    for number, draft in enumerate(drafts, start=1):
        show_draft(number, draft)
        if draft.network != "x":
            print(f"{NETWORKS[draft.network].name} is preview only.")
            continue
        if draft.status != "valid" or draft.text is None:
            continue
        if not _approve_draft():
            print("Declined. The draft was skipped.")
            continue
        send_failed, stop = _send_approved_draft(draft.text, draft.article.url)
        failed = failed or send_failed
        if stop:
            return 1
    return int(failed)

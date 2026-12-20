import sys
from dataclasses import dataclass
from typing import TYPE_CHECKING

from news_proxy import Article
from post import PublishHistoryError, publish_approved_post
from post_history import PendingPostError
from social_proxy import PublishStatus
from .networks import NETWORKS

if TYPE_CHECKING:
    from .graph import DraftPreview


def _display_source_text(text: str) -> str:
    return "".join(char if char.isprintable() else ascii(char)[1:-1] for char in text)


def show_fetched_articles(number: int, articles: tuple[tuple[str, Article], ...]) -> None:
    lines = [f"Search {number} results ({len(articles)} usable)"]
    for identifier, article in articles:
        title = _display_source_text(article.title)
        publisher = f" ({_display_source_text(article.publisher)})" if article.publisher else ""
        lines.extend((f"  {identifier}  {title}{publisher}", f"    {_display_source_text(article.url)}"))
    print("\n".join(lines), end="\n\n", flush=True)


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


def _approve_draft(network: str) -> bool:
    return input(f"Publish this exact draft to {NETWORKS[network].name}? [y/N] ").strip().lower() in {"y", "yes"}


@dataclass(frozen=True)
class DeliveryResult:
    status: str
    message: str
    pause: bool = False
    interrupted: bool = False

    @property
    def failed(self) -> bool:
        return self.status in {"Rejected", "Unknown", "Failed", "Blocked", "Published, history pending"}


def _send_approved_draft(text: str, source_url: str, *, network: str) -> DeliveryResult:
    name = NETWORKS[network].name
    try:
        result = publish_approved_post(text, network=network, source_url=source_url)
    except PublishHistoryError as exc:
        return DeliveryResult("Published, history pending", str(exc), pause=True)
    except PendingPostError as exc:
        return DeliveryResult("Blocked", str(exc), pause=True)
    except RuntimeError as exc:
        return DeliveryResult("Failed", f"Publish failed. {exc}", pause=True)

    if result is None:
        return DeliveryResult("Skipped", f"This post is already in {name} history.")
    if result.status is PublishStatus.PUBLISHED:
        return DeliveryResult("Published", f"Posted to {name} (ID {result.post_id}).")
    if result.status is PublishStatus.UNKNOWN:
        return DeliveryResult(
            "Unknown", f"{name} publish outcome is unknown. {result.message}",
            pause=True, interrupted=result.interrupted,
        )
    return DeliveryResult("Rejected", result.message)


class PublishBatch:
    """Track results for the current review. Send only drafts the operator approved."""

    def __init__(self) -> None:
        self.results: list[tuple[int, str, DeliveryResult]] = []
        self.paused: set[str] = set()
        self.interrupted = False

    def record(self, number: int, network: str, result: DeliveryResult) -> None:
        self.results.append((number, network, result))
        if result.pause:
            self.paused.add(network)
        self.interrupted = self.interrupted or result.interrupted
        print(result.message, file=sys.stderr if result.failed else sys.stdout, flush=True)

    def send(self, number: int, draft: "DraftPreview") -> None:
        if self.interrupted or draft.network in self.paused:
            self.record(number, draft.network, DeliveryResult("Skipped", "The send is paused."))
        elif draft.status == "valid" and draft.text is not None:
            self.record(number, draft.network, _send_approved_draft(
                draft.text, draft.article.url, network=draft.network
            ))

    def finish(self, *, canceled: bool = False) -> int:
        if self.results:
            print("\nPublish results:")
            for number, network, result in self.results:
                print(f"Draft {number} ({NETWORKS[network].name}): {result.status}")
        if canceled or self.interrupted:
            print("Canceled. The remaining drafts were skipped.", file=sys.stderr)
            return 130
        return int(any(result.failed for _, _, result in self.results))


def review_and_publish(drafts: "tuple[DraftPreview, ...]") -> int:
    batch = PublishBatch()
    try:
        for number, draft in enumerate(drafts, start=1):
            show_draft(number, draft)
            if draft.status != "valid" or draft.text is None:
                continue
            if draft.network in batch.paused:
                batch.record(number, draft.network, DeliveryResult(
                    "Skipped", "Check the previous result before sending another post to this network."
                ))
                continue
            if not _approve_draft(draft.network):
                batch.record(number, draft.network, DeliveryResult("Declined", "Declined. The draft was skipped."))
                continue
            batch.send(number, draft)
            if batch.interrupted:
                break
    except (EOFError, KeyboardInterrupt):
        return batch.finish(canceled=True)
    return batch.finish()

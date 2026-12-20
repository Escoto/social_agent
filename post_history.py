import argparse
import json
import os
import re
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import BinaryIO, TypedDict
from urllib.parse import parse_qsl, urlsplit


LOG_PATH = Path(__file__).with_name("log.jsonl")
LEGACY_LOG_PATH = LOG_PATH.with_suffix(".json")
HISTORY_LIMIT = 15
READ_BLOCK_SIZE = 8192
TRAILING_URL = re.compile(r"(?:^|\s)(https?://\S+)\s*$", re.IGNORECASE)
TRAILING_HASHTAGS = re.compile(r"(?:\s+#[\w]+)+\s*$")
LINK_PATTERN = re.compile(
    r"[a-z][a-z0-9+.-]*://|www\.|\b[\w-]+(?:\.[\w-]+)*\.[^\W\d_]{2,}\b",
    re.IGNORECASE,
)
ArticleKey = tuple[str, str, tuple[tuple[str, str], ...]]


class PendingXPost(TypedDict):
    post: str
    source_url: str | None


def contains_link(text: str) -> bool:
    """Flag web addresses, including domain names written without a scheme."""
    return bool(LINK_PATTERN.search(text))


def _is_post_record(entry: object) -> bool:
    return (
        isinstance(entry, dict)
        and isinstance(entry.get("date"), str)
        and isinstance(entry.get("post"), str)
        and isinstance(entry.get("source_url", ""), str)
    )


def _load_legacy_posts() -> list[dict[str, str]]:
    try:
        history = json.loads(LEGACY_LOG_PATH.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as exc:
        raise RuntimeError("Could not read the legacy log.json.") from exc

    posts = history.get("posts") if isinstance(history, dict) else None
    if not isinstance(posts, list) or any(not _is_post_record(entry) for entry in posts):
        raise RuntimeError("log.json must contain a posts list with date and post strings.")
    return posts


def _encode_post(entry: dict[str, str]) -> bytes:
    return (json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


def migrate_legacy_history() -> int:
    """Copy the existing history once, preserving the original file."""
    if LOG_PATH.exists() or not LEGACY_LOG_PATH.exists():
        return 0

    posts = _load_legacy_posts()
    file = NamedTemporaryFile(mode="wb", dir=LOG_PATH.parent, delete=False)
    temp_path = Path(file.name)
    try:
        with file:
            for entry in posts:
                file.write(_encode_post(entry))
        # Install the complete file without replacing an archive another run created.
        os.link(temp_path, LOG_PATH)
    except FileExistsError:
        return 0
    finally:
        temp_path.unlink(missing_ok=True)
    return len(posts)


def _read_tail(file: BinaryIO, limit: int) -> list[bytes]:
    offset = file.seek(0, os.SEEK_END)
    remainder = b""
    latest = []
    while offset and len(latest) < limit:
        size = min(offset, READ_BLOCK_SIZE)
        offset -= size
        file.seek(offset)
        lines = (file.read(size) + remainder).split(b"\n")
        # The first fragment may continue in the previous block.
        remainder = lines[0]
        for line in reversed(lines[1:]):
            if line.strip():
                latest.append(line)
                if len(latest) == limit:
                    break

    if len(latest) < limit and remainder.strip():
        latest.append(remainder)
    return latest[::-1]


def load_recent_posts(limit: int = HISTORY_LIMIT) -> list[dict[str, str]]:
    if limit < 1:
        raise ValueError("The history limit must be at least 1.")
    try:
        with LOG_PATH.open("rb") as file:
            posts = [json.loads(line) for line in _read_tail(file, limit)]
    except FileNotFoundError:
        return _load_legacy_posts()[-limit:]
    except (OSError, ValueError) as exc:
        raise RuntimeError("Could not read recent entries from log.jsonl.") from exc

    if any(not _is_post_record(entry) for entry in posts):
        raise RuntimeError("Each log.jsonl record must contain date and post strings.")
    return posts


def record_published_post(
    post: str, *, source_url: str | None = None, post_id: str | None = None
) -> None:
    migrate_legacy_history()
    date = datetime.now(timezone.utc).isoformat(timespec="seconds")
    entry = {"date": date, "post": post, "network": "x"}
    if source_url:
        entry["source_url"] = source_url
    if post_id:
        entry["post_id"] = post_id

    with LOG_PATH.open("a+b") as file:
        record = _encode_post(entry)
        if file.seek(0, os.SEEK_END):
            file.seek(-1, os.SEEK_END)
            if file.read(1) != b"\n":
                record = b"\n" + record
        file.write(record)
        file.flush()
        os.fsync(file.fileno())


def has_confirmed_x_post(*, text: str | None = None, post_id: str | None = None) -> bool:
    """Check all confirmed X records, including records without a network field."""
    def matches(entry: dict[str, str]) -> bool:
        return entry.get("network", "x") == "x" and (
            (post_id is not None and entry.get("post_id") == post_id)
            or (text is not None and entry["post"].strip() == text.strip())
        )

    try:
        with LOG_PATH.open(encoding="utf-8") as file:
            for line in file:
                if not line.strip():
                    continue
                entry = json.loads(line)
                if not _is_post_record(entry):
                    raise ValueError("Invalid history record.")
                if matches(entry):
                    return True
            return False
    except FileNotFoundError:
        return any(matches(entry) for entry in _load_legacy_posts())
    except (OSError, ValueError) as exc:
        raise RuntimeError("Could not verify confirmed X posts in log.jsonl.") from exc


def _pending_x_path() -> Path:
    return LOG_PATH.with_name("pending_x_post.json")


class PendingXPostError(RuntimeError):
    """An earlier X send needs to finish or be checked by the operator."""


@contextmanager
def lock_x_publish():
    """Keep local sends and recovery operations separate until the handle closes."""
    try:
        handle = LOG_PATH.with_name(".x_publish.lock").open("a+b")
    except OSError as exc:
        raise RuntimeError("Could not open the local X publish lock.") from exc
    with handle:
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise PendingXPostError("Could not lock X history. Wait for other publisher commands to exit.") from exc
        yield


def reserve_x_post(text: str, source_url: str | None) -> None:
    """Record the exact request before sending it. Allow one pending send at a time."""
    request = {"post": text, "source_url": source_url}
    try:
        with _pending_x_path().open("x", encoding="utf-8") as file:
            json.dump(request, file, ensure_ascii=False)
            file.flush()
            os.fsync(file.fileno())
    except FileExistsError:
        raise PendingXPostError(
            "An X post is pending. Check the X account and use post_history.py "
            "--pending-x-post before you try again."
        ) from None
    except OSError as exc:
        raise RuntimeError("Could not save the pending X post.") from exc


def clear_pending_x_post() -> None:
    try:
        _pending_x_path().unlink()
    except OSError as exc:
        raise RuntimeError("Could not clear the pending X post.") from exc


def load_pending_x_post() -> PendingXPost | None:
    try:
        request = json.loads(_pending_x_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise RuntimeError("Could not read the pending X post.") from exc
    if (
        not isinstance(request, dict)
        or not isinstance(request.get("post"), str)
        or not isinstance(request.get("source_url"), (str, type(None)))
    ):
        raise RuntimeError("Invalid pending X post record.")
    return {"post": request["post"], "source_url": request.get("source_url")}


def reconcile_x_post(outcome: str) -> None:
    """Apply the operator's verified result."""
    with lock_x_publish():
        pending = load_pending_x_post()
        if pending is None:
            raise RuntimeError("There is no pending X post.")
        if outcome != "absent":
            if not outcome.isascii() or not outcome.isdecimal():
                raise RuntimeError("Enter the confirmed X post ID or absent after you check X.")
            if not has_confirmed_x_post(post_id=outcome):
                record_published_post(
                    pending["post"], source_url=pending["source_url"], post_id=outcome
                )
        clear_pending_x_post()


def _normalized_post_text(post: str) -> str:
    body = TRAILING_URL.sub("", post)
    body = TRAILING_HASHTAGS.sub("", body)
    return " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", body).casefold()))


def was_posted(post: str, recent_posts: list[dict[str, str]]) -> bool:
    normalized = _normalized_post_text(post)
    return any(
        post.strip() == entry["post"].strip()
        or (normalized and normalized == _normalized_post_text(entry["post"]))
        for entry in recent_posts
    )


def article_key(post_or_url: str) -> ArticleKey | None:
    """Compare publisher links while ignoring common tracking parameters."""
    match = TRAILING_URL.search(post_or_url)
    if not match:
        return None
    try:
        link = urlsplit(match[1])
        if not link.hostname:
            return None
    except ValueError:
        return None

    query = tuple(sorted(
        (key, value)
        for key, value in parse_qsl(link.query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in {"fbclid", "gclid"}
    ))
    return link.hostname.removeprefix("www."), link.path.rstrip("/"), query


def recent_article_keys(recent_posts: list[dict[str, str]]) -> set[ArticleKey]:
    return {
        key
        for entry in recent_posts
        if (key := article_key(entry.get("source_url") or entry["post"])) is not None
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Print the most recent published X posts.")
    parser.add_argument("--limit", type=int, default=HISTORY_LIMIT, help="Number of posts to show (default: 15).")
    recovery = parser.add_mutually_exclusive_group()
    recovery.add_argument("--pending-x-post", action="store_true", help="Show the pending X post.")
    recovery.add_argument(
        "--resolve-x-post", metavar="POST_ID_OR_ABSENT",
        help="Record a verified outcome after all publisher commands exit.",
    )
    args = parser.parse_args()
    if args.limit < 1:
        parser.error("--limit must be at least 1.")
    try:
        if args.resolve_x_post:
            reconcile_x_post(args.resolve_x_post)
            print("Resolved the pending X post.")
        else:
            records = load_pending_x_post() if args.pending_x_post else load_recent_posts(args.limit)
            print(json.dumps(records, indent=2))
    except (RuntimeError, OSError) as exc:
        raise SystemExit(str(exc)) from None

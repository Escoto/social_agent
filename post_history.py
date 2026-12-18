import argparse
import json
import os
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import BinaryIO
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


def record_published_post(post: str, *, source_url: str | None = None) -> None:
    migrate_legacy_history()
    date = datetime.now(timezone.utc).isoformat(timespec="seconds")
    entry = {"date": date, "post": post}
    if source_url:
        entry["source_url"] = source_url

    with LOG_PATH.open("a+b") as file:
        record = _encode_post(entry)
        if file.seek(0, os.SEEK_END):
            file.seek(-1, os.SEEK_END)
            if file.read(1) != b"\n":
                record = b"\n" + record
        file.write(record)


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
    args = parser.parse_args()
    if args.limit < 1:
        parser.error("--limit must be at least 1.")
    try:
        print(json.dumps(load_recent_posts(args.limit), indent=2))
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from None

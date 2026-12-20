import argparse
import json
import os
import re
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, BinaryIO, TypedDict
from urllib.parse import parse_qsl, urlsplit


LOG_PATH = Path(__file__).with_name("log.jsonl")
LEGACY_LOG_PATH = LOG_PATH.with_suffix(".json")
HISTORY_LIMIT = 15
SCHEMA_VERSION = 1
READ_BLOCK_SIZE = 8192
TRAILING_URL = re.compile(r"(?:^|\s)(https?://\S+)\s*$", re.IGNORECASE)
TRAILING_HASHTAGS = re.compile(r"(?:\s+#[\w]+)+\s*$")
LINK_PATTERN = re.compile(
    r"[a-z][a-z0-9+.-]*://|www\.|\b[\w-]+(?:\.[\w-]+)*\.[^\W\d_]{2,}\b",
    re.IGNORECASE,
)
ArticleKey = tuple[str, str, tuple[tuple[str, str], ...]]
HistoryRecord = dict[str, Any]


class PendingPost(TypedDict):
    post: str
    source_url: str | None
    account_id: str | None


def contains_link(text: str) -> bool:
    """Flag web addresses, including domain names written without a scheme."""
    return bool(LINK_PATTERN.search(text))


def _is_post_record(entry: object) -> bool:
    return (
        isinstance(entry, dict)
        and isinstance(entry.get("date"), str)
        and isinstance(entry.get("post"), str)
        and all(isinstance(entry.get(key), (str, type(None)))
                for key in ("source_url", "account_id", "post_id"))
        and isinstance(entry.get("network", "x"), str)
    )


def _parse_legacy_posts(source: str) -> list[HistoryRecord]:
    history = json.loads(source)
    posts = history.get("posts") if isinstance(history, dict) else None
    if not isinstance(posts, list) or any(not _is_post_record(entry) for entry in posts):
        raise ValueError("Invalid legacy history.")
    return posts


def _load_legacy_posts() -> list[HistoryRecord]:
    try:
        return _parse_legacy_posts(LEGACY_LOG_PATH.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as exc:
        raise RuntimeError("Could not read the legacy log.json.") from exc

def _encode_post(entry: HistoryRecord) -> bytes:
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


def _reverse_lines(file: BinaryIO) -> Iterator[bytes]:
    offset = file.seek(0, os.SEEK_END)
    remainder = b""
    while offset:
        size = min(offset, READ_BLOCK_SIZE)
        offset -= size
        file.seek(offset)
        lines = (file.read(size) + remainder).split(b"\n")
        # The first fragment may continue in the previous block.
        remainder = lines[0]
        yield from (line for line in reversed(lines[1:]) if line.strip())
    if remainder.strip():
        yield remainder


def _matches_destination(entry: HistoryRecord, network: str | None, account_id: str | None) -> bool:
    return (network is None or entry.get("network", "x") == network) and (
        account_id is None or entry.get("account_id") in (None, account_id)
    )


def load_recent_posts(
    limit: int = HISTORY_LIMIT, *, network: str | None = None, account_id: str | None = None
) -> list[HistoryRecord]:
    if limit < 1:
        raise ValueError("The history limit must be at least 1.")
    try:
        with LOG_PATH.open("rb") as file:
            posts = []
            for line in _reverse_lines(file):
                entry = json.loads(line)
                if not _is_post_record(entry):
                    raise ValueError("Invalid history record.")
                if _matches_destination(entry, network, account_id):
                    posts.append(entry)
                    if len(posts) == limit:
                        break
            return posts[::-1]
    except FileNotFoundError:
        return [entry for entry in _load_legacy_posts()
                if _matches_destination(entry, network, account_id)][-limit:]
    except (OSError, ValueError) as exc:
        raise RuntimeError("Could not read recent entries from log.jsonl.") from exc

def record_published_post(
    post: str, *, source_url: str | None = None, post_id: str | None = None,
    network: str = "x", account_id: str | None = None,
) -> None:
    migrate_legacy_history()
    date = datetime.now(timezone.utc).isoformat(timespec="seconds")
    entry = {
        "schema_version": SCHEMA_VERSION, "date": date, "post": post, "network": network,
        "source_url": source_url, "account_id": account_id, "post_id": post_id,
    }

    with LOG_PATH.open("a+b") as file:
        record = _encode_post(entry)
        if file.seek(0, os.SEEK_END):
            file.seek(-1, os.SEEK_END)
            if file.read(1) != b"\n":
                record = b"\n" + record
        file.write(record)
        file.flush()
        os.fsync(file.fileno())


@dataclass(frozen=True)
class HistoryMigration:
    source: Path | None
    records: int
    updates: int
    backup: Path | None = None


def _migrate_history(*, apply: bool) -> HistoryMigration:
    source = LOG_PATH if LOG_PATH.exists() else LEGACY_LOG_PATH
    try:
        original = source.read_bytes()
    except FileNotFoundError:
        return HistoryMigration(None, 0, 0)
    try:
        decoded = original.decode("utf-8-sig")
        if source == LOG_PATH:
            records = [json.loads(line) for line in decoded.split("\n") if line.strip()]
        else:
            records = _parse_legacy_posts(decoded)
        if any(not _is_post_record(entry) for entry in records):
            raise ValueError("Invalid publishing history record.")
        if any(entry.get("schema_version", SCHEMA_VERSION) != SCHEMA_VERSION for entry in records):
            raise ValueError("Unsupported history schema version.")
    except ValueError as exc:
        raise RuntimeError(f"Could not migrate {source.name}. Check its format and schema version.") from exc

    updated = [
        {"schema_version": SCHEMA_VERSION, "network": "x", "account_id": None,
         "post_id": None, "source_url": None, **entry}
        for entry in records
    ]
    updates = sum(before != after for before, after in zip(records, updated))
    if not apply or (source == LOG_PATH and not updates):
        return HistoryMigration(source, len(records), updates)

    backup_dir = LOG_PATH.parent / ".history-backups"
    backup_dir.mkdir(exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup = backup_dir / f"{source.name}.{timestamp}.bak"
    with backup.open("xb") as file:
        file.write(original)
        file.flush()
        os.fsync(file.fileno())

    file = NamedTemporaryFile(mode="wb", dir=backup_dir, delete=False)
    staged = Path(file.name)
    try:
        with file:
            for entry in updated:
                file.write(_encode_post(entry))
            file.flush()
            os.fsync(file.fileno())
        os.replace(staged, LOG_PATH)
    finally:
        staged.unlink(missing_ok=True)
    return HistoryMigration(source, len(records), updates, backup)


def migrate_history(*, apply: bool = False) -> HistoryMigration:
    if apply:
        with lock_publish():
            return _migrate_history(apply=True)
    return _migrate_history(apply=False)


def has_confirmed_post(
    *, network: str, account_id: str | None = None,
    text: str | None = None, post_id: str | None = None,
) -> bool:
    """Check all confirmed records for a destination, including older X records."""
    def matches(entry: HistoryRecord) -> bool:
        return _matches_destination(entry, network, account_id) and (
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
        raise RuntimeError("Could not verify confirmed posts in log.jsonl.") from exc


def _pending_path(network: str) -> Path:
    if network not in ("x", "linkedin"):
        raise ValueError("Unknown publish network.")
    return LOG_PATH.with_name(f"pending_{network}_post.json")


class PendingPostError(RuntimeError):
    """An earlier send needs to finish or be checked by the operator."""


@contextmanager
def lock_publish():
    """Keep local sends and recovery operations separate until the handle closes."""
    try:
        handle = LOG_PATH.with_name(".x_publish.lock").open("a+b")
    except OSError as exc:
        raise RuntimeError("Could not open the local publish lock.") from exc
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
            raise PendingPostError("Could not lock publish history. Wait for other publisher commands to exit.") from exc
        yield


def reserve_post(network: str, text: str, source_url: str | None, account_id: str | None = None) -> None:
    """Record the exact request before sending it. Allow one pending send per network."""
    request = {"post": text, "source_url": source_url, "account_id": account_id}
    try:
        with _pending_path(network).open("x", encoding="utf-8") as file:
            json.dump(request, file, ensure_ascii=False)
            file.flush()
            os.fsync(file.fileno())
    except FileExistsError:
        raise PendingPostError(
            f"A post is pending for {network}. Check the account and use post_history.py "
            f"--network {network} --pending-post before you try again."
        ) from None
    except OSError as exc:
        raise RuntimeError("Could not save the pending post.") from exc


def clear_pending_post(network: str) -> None:
    try:
        _pending_path(network).unlink()
    except OSError as exc:
        raise RuntimeError("Could not clear the pending post.") from exc


def load_pending_post(network: str) -> PendingPost | None:
    try:
        request = json.loads(_pending_path(network).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise RuntimeError("Could not read the pending post.") from exc
    if (
        not isinstance(request, dict)
        or not isinstance(request.get("post"), str)
        or not isinstance(request.get("source_url"), (str, type(None)))
        or not isinstance(request.get("account_id"), (str, type(None)))
    ):
        raise RuntimeError("Invalid pending post record.")
    return {
        "post": request["post"], "source_url": request.get("source_url"),
        "account_id": request.get("account_id"),
    }


def reconcile_post(network: str, outcome: str) -> None:
    """Apply the operator's verified result."""
    with lock_publish():
        pending = load_pending_post(network)
        if pending is None:
            raise RuntimeError(f"There is no pending post for {network}.")
        if outcome != "absent":
            id_format = r"[0-9]+" if network == "x" else r"urn:li:(?:share|ugcPost):[0-9]+"
            if not re.fullmatch(id_format, outcome):
                raise RuntimeError("Enter the confirmed post ID or absent after you check the account.")
            if not has_confirmed_post(network=network, post_id=outcome):
                record_published_post(
                    pending["post"], source_url=pending["source_url"], post_id=outcome,
                    network=network, account_id=pending["account_id"],
                )
        clear_pending_post(network)


def _normalized_post_text(post: str) -> str:
    body = TRAILING_URL.sub("", post)
    body = TRAILING_HASHTAGS.sub("", body)
    return " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", body).casefold()))


def was_posted(post: str, recent_posts: list[HistoryRecord]) -> bool:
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


def recent_article_keys(recent_posts: list[HistoryRecord]) -> set[ArticleKey]:
    return {
        key
        for entry in recent_posts
        if (key := article_key(entry.get("source_url") or entry["post"])) is not None
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Show or manage local publish history.")
    parser.add_argument("--limit", type=int, default=HISTORY_LIMIT, help="Number of posts to show (default: 15).")
    parser.add_argument("--network", choices=("x", "linkedin", "all"), default="x")
    recovery = parser.add_mutually_exclusive_group()
    recovery.add_argument("--pending-x-post", action="store_true", help="Show the pending X post.")
    recovery.add_argument("--pending-post", action="store_true", help="Show the selected network's pending post.")
    recovery.add_argument(
        "--migrate-history", nargs="?", const="dry-run", choices=("dry-run", "apply"),
        help="Preview the history migration. Use apply to back up and update the log.",
    )
    recovery.add_argument(
        "--resolve-x-post", metavar="POST_ID_OR_ABSENT",
        help="Record a verified outcome after all publisher commands exit.",
    )
    recovery.add_argument("--resolve-post", metavar="POST_ID_OR_ABSENT")
    args = parser.parse_args()
    if args.limit < 1:
        parser.error("--limit must be at least 1.")
    try:
        if args.migrate_history:
            migration = migrate_history(apply=args.migrate_history == "apply")
            print(f"History records: {migration.records}. Records to backfill or backfilled: {migration.updates}.")
            if migration.backup:
                print(f"Backup: {migration.backup}")
        elif args.resolve_x_post:
            reconcile_post("x", args.resolve_x_post)
            print("Resolved the pending X post.")
        elif args.pending_x_post:
            print(json.dumps(load_pending_post("x"), indent=2))
        elif args.resolve_post or args.pending_post:
            if args.network == "all":
                parser.error("Select x or linkedin for a pending post.")
            if args.resolve_post:
                reconcile_post(args.network, args.resolve_post)
                print("Resolved the pending post.")
            else:
                print(json.dumps(load_pending_post(args.network), indent=2))
        else:
            records = load_recent_posts(args.limit, network=None if args.network == "all" else args.network)
            print(json.dumps(records, indent=2))
    except (RuntimeError, OSError) as exc:
        raise SystemExit(str(exc)) from None

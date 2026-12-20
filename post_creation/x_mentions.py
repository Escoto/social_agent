"""Match configured X handles to names in the article and draft."""

import json
import re
from pathlib import Path


def load_x_mentions() -> dict[str, str]:
    location = "~/social_agent/x_mentions.json"
    try:
        path = Path.home() / "social_agent" / "x_mentions.json"
        entries = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RuntimeError):
        raise RuntimeError(f"Could not read {location} as JSON.") from None

    if not isinstance(entries, dict) or any(
        len(name.split()) < 2 or not name.isprintable()
        or not isinstance(handle, str) or not re.fullmatch(r"@[a-zA-Z0-9_]{1,15}", handle)
        for name, handle in entries.items()
    ):
        raise RuntimeError(f"Use full names and X handles starting with @ in {location}.")
    return entries


def article_mentions(title: str, summary: str, handles: dict[str, str]) -> dict[str, str]:
    return {
        name: handle for name, handle in handles.items()
        if _name_pattern(name).search(title) or _name_pattern(name).search(summary)
    }


def insert_x_mentions(text: str, handles: dict[str, str]) -> str:
    for name in sorted(handles, key=len, reverse=True):
        match = _name_pattern(name).search(text)
        if match is None:
            continue
        handle = handles[name]
        # A leading mention limits where the post appears in home timelines.
        replacement = handle if match.start() else f"{name.split()[0]} ({handle})"
        text = text[:match.start()] + replacement + text[match.end():]
    return text


def _name_pattern(name: str) -> re.Pattern[str]:
    words = r"\s+".join(re.escape(word) for word in name.split())
    return re.compile(rf"(?<![\w@#-]){words}(?![\w-])", re.IGNORECASE)

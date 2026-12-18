"""Draft and validate a post, with one hashtag retry when needed."""

import json
import os
import re
from pathlib import Path

from dotenv import dotenv_values

from llm_proxy import LLMBackend, LLMProxy
from post_history import article_key, contains_link, load_recent_posts, recent_article_keys, was_posted

from ._config import ENV_FILE
from .prompts import (
    CUSTOM_VOICE_INSTRUCTIONS,
    DRAFT_INSTRUCTIONS,
    DRAFT_SCHEMA,
    HASHTAG_INSTRUCTIONS,
    HASHTAG_SCHEMA,
)


POST_BODY_LIMIT = 280
CUSTOM_VOICE_FILE = Path(__file__).with_name("custom_voice.md")


class NoSuitableStory(RuntimeError):
    """The model did not select an article."""


def create_drafter() -> LLMProxy:
    settings = dotenv_values(ENV_FILE)
    secret_names = {
        "FREENEWS_API_KEY", "FREENEWS_API_TOKEN",
        "CONSUMER_KEY", "CONSUMER_SECRET", "ACCESS_TOKEN", "ACCESS_TOKEN_SECRET",
    }
    environment = {
        key: value
        for key, value in os.environ.items()
        if key.upper() not in secret_names and not key.upper().startswith("X_POSTING_")
    }
    return LLMProxy(
        backend=os.getenv("LLM_BACKEND") or settings.get("LLM_BACKEND"),
        model=os.getenv("LLM_MODEL") or settings.get("LLM_MODEL"),
        environment=environment,
    )


def _valid_hashtags(hashtags: object, max_characters: int) -> bool:
    if not isinstance(hashtags, list) or not 1 <= len(hashtags) <= 2:
        return False
    if any(
        not isinstance(tag, str) or not re.fullmatch(r"#[A-Za-z][A-Za-z0-9_]*", tag)
        for tag in hashtags
    ):
        return False
    return (
        len({tag.casefold() for tag in hashtags}) == len(hashtags)
        and len(" ".join(hashtags)) <= max_characters
    )


def read_custom_voice() -> str:
    try:
        return CUSTOM_VOICE_FILE.read_text(encoding="utf-8-sig").strip()
    except FileNotFoundError:
        return ""
    except (OSError, ValueError) as exc:
        raise RuntimeError("Could not read post_creation/custom_voice.md.") from exc


def get_tweet(stories: str, *, drafter: LLMBackend | None = None) -> tuple[str, str]:
    """Return the post text and the selected article URL separately."""
    if drafter is None:
        drafter = create_drafter()
    recent_posts = load_recent_posts()
    recent_sources = recent_article_keys(recent_posts)
    articles = json.loads(stories)
    for article in articles:
        article["previously_posted"] = article_key(article["url"]) in recent_sources
    context: dict[str, object] = {
        "articles": [
            {key: value for key, value in article.items() if key != "url"}
            for article in articles
        ],
        "recent_posts": [{"date": entry["date"], "post": entry["post"]} for entry in recent_posts],
    }
    instructions = DRAFT_INSTRUCTIONS
    custom_voice = read_custom_voice()
    if custom_voice:
        instructions += "\n\n" + CUSTOM_VOICE_INSTRUCTIONS
        context["custom_voice"] = custom_voice
    draft = drafter.generate_json(instructions=instructions, schema=DRAFT_SCHEMA, context=context)
    try:
        body = draft["body"]
        source_number = draft["source_number"]
        revisit_reason = draft["revisit_reason"]
    except KeyError as exc:
        raise RuntimeError("The drafting backend returned an invalid draft.") from exc

    if body is None and source_number is None:
        skip_reason = draft.get("skip_reason")
        if isinstance(skip_reason, str):
            reason = " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", skip_reason).split())[:240]
            if reason:
                raise NoSuitableStory(f"The drafting backend skipped this batch. {reason}")
        raise NoSuitableStory("No suitable story to post.")
    if not isinstance(body, str) or type(source_number) is not int:
        raise RuntimeError("The drafting backend returned an invalid draft.")
    if not 1 <= source_number <= len(articles):
        raise RuntimeError("The drafting backend chose a source outside the article list.")
    body = body.strip()
    if (
        not body
        or not body.isprintable()
        or "@" in body
        or contains_link(body)
        or re.search(r"(?<!\S)#[A-Za-z]", body)
    ):
        raise RuntimeError("The drafting backend returned an invalid post body.")
    article = articles[source_number - 1]
    if was_posted(body, recent_posts):
        raise RuntimeError("The draft repeats a recent post.")
    if article["previously_posted"] and (
        not isinstance(revisit_reason, str) or not revisit_reason.strip()
    ):
        raise RuntimeError("The draft repeats a recent article without giving a new angle.")

    # Reserve one space before the first tag. Valid tags contain only ASCII.
    body_length = sum(1 if char.isascii() else 2 for char in body)
    hashtag_budget = POST_BODY_LIMIT - body_length - 1
    if hashtag_budget < 2:
        raise RuntimeError("The draft is too long to fit even one hashtag.")
    hashtags = draft.get("hashtags")
    if not _valid_hashtags(hashtags, hashtag_budget):
        print("Requesting hashtags for the existing draft...")
        try:
            repair = drafter.generate_json(
                instructions=HASHTAG_INSTRUCTIONS,
                schema=HASHTAG_SCHEMA,
                context={"draft": body, "max_hashtag_characters": hashtag_budget},
            )
        except RuntimeError as exc:
            raise RuntimeError(f"Could not repair the draft hashtags. {exc}") from exc
        hashtags = repair.get("hashtags")
        if not _valid_hashtags(hashtags, hashtag_budget):
            raise RuntimeError("The hashtag retry did not return valid tags that fit the draft.")

    return " ".join([body, *hashtags]), article["url"]

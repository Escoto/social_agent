"""Draft and validate a post, with one hashtag retry when needed."""

import json
import os
import re
from pathlib import Path

from dotenv import dotenv_values

from llm_proxy import LLMBackend, LLMProxy
from news_proxy import Article
from post_history import article_key, contains_link, load_recent_posts, recent_article_keys, was_posted

from ._config import ENV_FILE
from .prompts import (
    CUSTOM_VOICE_INSTRUCTIONS,
    DRAFT_INSTRUCTIONS,
    DRAFT_SCHEMA,
    HASHTAG_INSTRUCTIONS,
    HASHTAG_SCHEMA,
    LINKEDIN_DRAFT_INSTRUCTIONS,
    LINKEDIN_DRAFT_SCHEMA,
    NETWORK_VOICE_INSTRUCTIONS,
    SELECTED_DRAFT_INSTRUCTIONS,
    SELECTED_DRAFT_SCHEMA,
)
from .x_mentions import article_mentions, insert_x_mentions, load_x_mentions


POST_BODY_LIMIT = 280
CUSTOM_VOICE_FILE = Path(__file__).with_name("custom_voice.md")


class NoSuitableStory(RuntimeError):
    """The model could not prepare a suitable draft."""


def create_drafter() -> LLMProxy:
    settings = dotenv_values(ENV_FILE)
    secret_names = {
        "FREENEWS_API_KEY", "FREENEWS_API_TOKEN",
        "CONSUMER_KEY", "CONSUMER_SECRET", "ACCESS_TOKEN", "ACCESS_TOKEN_SECRET",
    }
    environment = {
        key: value
        for key, value in os.environ.items()
        if key.upper() not in secret_names
        and not key.upper().startswith(("X_POSTING_", "LINKEDIN_POSTING_"))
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


def _generate_draft(
    drafter: LLMBackend, *, instructions: str, schema: dict, context: dict, custom_voice: str
) -> dict:
    if custom_voice:
        instructions += "\n\n" + CUSTOM_VOICE_INSTRUCTIONS
        context["custom_voice"] = custom_voice
    return drafter.generate_json(instructions=instructions, schema=schema, context=context)


def get_tweet(stories: str, *, drafter: LLMBackend | None = None) -> tuple[str, str]:
    """Return the post text and the selected article URL separately."""
    if drafter is None:
        drafter = create_drafter()
    recent_posts = load_recent_posts(network="x")
    recent_sources = recent_article_keys(recent_posts)
    articles = json.loads(stories)
    handles = load_x_mentions()
    mentions_by_source = [
        article_mentions(article["title"], article.get("summary", ""), handles) for article in articles
    ]
    for article, mentions in zip(articles, mentions_by_source):
        article["previously_posted"] = article_key(article["url"]) in recent_sources
        article.pop("x_mention_names", None)
        if mentions:
            article["x_mention_names"] = list(mentions)
    context: dict[str, object] = {
        "articles": [
            {key: value for key, value in article.items() if key != "url"}
            for article in articles
        ],
        "recent_posts": [{"date": entry["date"], "post": entry["post"]} for entry in recent_posts],
    }
    draft = _generate_draft(
        drafter,
        instructions=DRAFT_INSTRUCTIONS,
        schema=DRAFT_SCHEMA,
        context=context,
        custom_voice=read_custom_voice(),
    )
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
    article = articles[source_number - 1]
    if article["previously_posted"] and (
        not isinstance(revisit_reason, str) or not revisit_reason.strip()
    ):
        raise RuntimeError("The draft repeats a recent article without giving a new angle.")

    mentions = mentions_by_source[source_number - 1]
    return _finish_x_draft(body, draft.get("hashtags"), drafter, recent_posts, mentions), article["url"]


def draft_selected_article(
    article: Article,
    *,
    drafter: LLMBackend,
    recent_posts: list[dict[str, str]],
    custom_voice: str,
) -> str:
    """Draft one article. Keep its source URL and recent posts in the application."""
    instructions = SELECTED_DRAFT_INSTRUCTIONS
    if custom_voice:
        instructions += "\n\n" + NETWORK_VOICE_INSTRUCTIONS
    mentions = article_mentions(article.title, article.summary, load_x_mentions())
    context = _selected_article_context(article)
    if mentions:
        context["x_mention_names"] = list(mentions)
    draft = _generate_draft(
        drafter,
        instructions=instructions,
        schema=SELECTED_DRAFT_SCHEMA,
        context=context,
        custom_voice=custom_voice,
    )
    if not isinstance(draft, dict) or set(draft) != {"body", "hashtags"}:
        raise RuntimeError("The drafting backend returned an invalid draft.")
    body, hashtags = draft["body"], draft["hashtags"]
    if body is None and hashtags == []:
        raise NoSuitableStory("No suitable draft for this article.")
    if not isinstance(body, str):
        raise RuntimeError("The drafting backend returned an invalid draft.")
    return _finish_x_draft(body, hashtags, drafter, recent_posts, mentions)


def _selected_article_context(article: Article) -> dict:
    return {"article": {
        "title": article.title,
        "summary": article.summary,
        "publisher": article.publisher,
        "published_at": article.published_at,
    }}


def draft_linkedin_article(
    article: Article,
    *,
    drafter: LLMBackend,
    recent_posts: list[dict[str, str]],
    custom_voice: str,
) -> str:
    instructions = LINKEDIN_DRAFT_INSTRUCTIONS
    if custom_voice:
        instructions += "\n\n" + NETWORK_VOICE_INSTRUCTIONS
    draft = _generate_draft(
        drafter, instructions=instructions, schema=LINKEDIN_DRAFT_SCHEMA,
        context=_selected_article_context(article), custom_voice=custom_voice,
    )
    if not isinstance(draft, dict) or set(draft) != {"body"}:
        raise RuntimeError("The drafting backend returned an invalid LinkedIn draft.")
    body = draft["body"]
    if body is None:
        raise NoSuitableStory("No suitable draft for this article.")
    if not isinstance(body, str):
        raise RuntimeError("The drafting backend returned an invalid LinkedIn draft.")
    body = body.strip()
    if (
        not body
        or len(body) > 1500
        or any(not char.isprintable() and char != "\n" for char in body)
        or contains_link(body)
    ):
        raise RuntimeError("The drafting backend returned an invalid LinkedIn post body.")
    if was_posted(body, recent_posts):
        raise RuntimeError("The draft repeats a recent post.")
    return body


def _finish_x_draft(
    body: str, hashtags: object, drafter: LLMBackend, recent_posts: list[dict[str, str]], mentions: dict[str, str]
) -> str:
    body = body.strip()
    if (
        not body
        or not body.isprintable()
        or "@" in body
        or "＠" in body
        or contains_link(body)
        or re.search(r"(?<!\S)#[A-Za-z]", body)
    ):
        raise RuntimeError("The drafting backend returned an invalid post body.")
    if was_posted(body, recent_posts):
        raise RuntimeError("The draft repeats a recent post.")
    text = _add_hashtags(body, hashtags, drafter)
    rendered = insert_x_mentions(text, mentions)
    if rendered == text or _x_length(rendered) > POST_BODY_LIMIT:
        return text
    if was_posted(rendered, recent_posts):
        raise RuntimeError("The draft repeats a recent post.")
    return rendered


def _x_length(text: str) -> int:
    return sum(1 if char.isascii() else 2 for char in text)


def _add_hashtags(body: str, hashtags: object, drafter: LLMBackend) -> str:
    # Reserve one space before the first tag. Valid tags contain only ASCII.
    hashtag_budget = POST_BODY_LIMIT - _x_length(body) - 1
    if hashtag_budget < 2:
        raise RuntimeError("The draft is too long to fit even one hashtag.")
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

    return " ".join([body, *hashtags])

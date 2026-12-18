from dataclasses import dataclass
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context

from news_proxy import Article
from post_creation import get_tweet
from post_creation.candidates import (
    default_news_query,
    news_settings,
    search_candidates,
    serialize_candidates,
)
from post_creation.drafting import NoSuitableStory, create_drafter, read_custom_voice
from post_history import article_key, load_recent_posts, recent_article_keys

from . import DEFAULT_SEARCH_LIMIT
from .decisions import Search, Select, choose_action, query_key


@dataclass(frozen=True)
class PreviewResult:
    searches: int
    reason: str
    draft: tuple[str, str] | None = None
    failed: bool = False


class PreviewState(TypedDict, total=False):
    query: str
    queries: list[str]
    articles: dict[str, Article]
    selected_id: str
    result: PreviewResult


def _merge_articles(earlier: dict[str, Article], new: list[Article]) -> dict[str, Article]:
    articles = earlier.copy()
    seen = {article_key(article.url) for article in articles.values()}
    for article in new:
        key = article_key(article.url)
        if key not in seen:
            articles[f"article-{len(articles) + 1}"] = article
            seen.add(key)
    return articles


def _after_search(state: PreviewState) -> Literal["decide", "__end__"]:
    return END if "result" in state else "decide"


def _after_decision(state: PreviewState) -> Literal["search", "write_draft", "__end__"]:
    if "result" in state:
        return END
    return "write_draft" if "selected_id" in state else "search"


def preview_x_post(*, max_searches: int = DEFAULT_SEARCH_LIMIT) -> PreviewResult:
    if max_searches < 1:
        raise ValueError("The search limit must be at least one.")

    try:
        settings = news_settings()
        model = create_drafter()
        custom_voice = read_custom_voice()
        recent_sources = recent_article_keys(load_recent_posts())
    except RuntimeError as exc:
        return PreviewResult(0, str(exc), failed=True)

    def search(state: PreviewState) -> PreviewState:
        query = state["query"]
        queries = [*state["queries"], query]
        try:
            candidates = search_candidates(settings, query)
        except RuntimeError as exc:
            return {"result": PreviewResult(len(queries), str(exc), failed=True)}
        return {"queries": queries, "articles": _merge_articles(state["articles"], candidates)}

    def decide(state: PreviewState) -> PreviewState:
        searches = len(state["queries"])
        articles = state["articles"]
        remaining = max_searches - searches
        context: dict[str, object] = {
            "articles": [
                {
                    "article_id": identifier,
                    "title": article.title,
                    "summary": article.summary,
                    "publisher": article.publisher,
                    "published_at": article.published_at,
                    "previously_posted": article_key(article.url) in recent_sources,
                }
                for identifier, article in articles.items()
            ],
            "queries": state["queries"],
            "searches_remaining": remaining,
        }
        if custom_voice:
            context["custom_voice"] = custom_voice
        try:
            decision = choose_action(model, context)
        except RuntimeError as exc:
            return {"result": PreviewResult(searches, str(exc), failed=True)}

        if isinstance(decision, Search):
            if query_key(decision.query) in {query_key(query) for query in state["queries"]}:
                reason = "The model requested a repeat search."
                return {"result": PreviewResult(searches, reason, failed=True)}
            if remaining == 0:
                return {"result": PreviewResult(searches, "The search limit was reached.")}
            return {"query": decision.query}

        if isinstance(decision, Select):
            if decision.article_id not in articles:
                reason = "The model selected an unknown article ID."
                return {"result": PreviewResult(searches, reason, failed=True)}
            return {"selected_id": decision.article_id}

        return {"result": PreviewResult(searches, "No suitable article to preview.")}

    def write_draft(state: PreviewState) -> PreviewState:
        searches = len(state["queries"])
        article = state["articles"][state["selected_id"]]
        try:
            draft = get_tweet(serialize_candidates([article]), drafter=model)
        except NoSuitableStory:
            return {"result": PreviewResult(searches, "No suitable article to preview.")}
        except RuntimeError as exc:
            return {"result": PreviewResult(searches, str(exc), failed=True)}
        return {"result": PreviewResult(searches, "One draft is ready for preview.", draft=draft)}

    graph = StateGraph(PreviewState)
    graph.add_node("search", search)
    graph.add_node("decide", decide)
    graph.add_node("write_draft", write_draft)
    graph.add_edge(START, "search")
    graph.add_conditional_edges("search", _after_search)
    graph.add_conditional_edges("decide", _after_decision)
    graph.add_edge("write_draft", END)

    initial = {"query": default_news_query(settings), "queries": [], "articles": {}}
    with tracing_context(enabled=False):
        state = graph.compile().invoke(initial, config={"recursion_limit": 2 * max_searches + 4})
        return state["result"]

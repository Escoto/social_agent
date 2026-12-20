from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context

from news_proxy import Article
from post_creation.candidates import (
    default_news_query,
    news_settings,
    search_candidates,
)
from post_creation.drafting import (
    NoSuitableStory,
    create_drafter,
    read_custom_voice,
)
from post_history import ArticleKey, article_key, load_recent_posts, recent_article_keys, was_posted

from . import DEFAULT_POST_LIMIT, DEFAULT_SEARCH_LIMIT
from .decisions import Search, Select, Selection, choose_action, query_key
from .networks import NETWORKS


@dataclass(frozen=True)
class DraftPreview:
    article_id: str
    network: str
    article: Article
    status: Literal["valid", "skipped", "failed"]
    text: str | None = None
    reason: str = ""


@dataclass(frozen=True)
class PreviewResult:
    searches: int
    reason: str
    drafts: tuple[DraftPreview, ...] = ()
    failed: bool = False


class PreviewState(TypedDict, total=False):
    query: str
    queries: list[str]
    articles: dict[str, Article]
    selections: tuple[Selection, ...]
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


def _after_decision(state: PreviewState) -> Literal["search", "write_drafts", "__end__"]:
    if "result" in state:
        return END
    return "write_drafts" if "selections" in state else "search"


def _plan_error(
    selections: tuple[Selection, ...],
    articles: dict[str, Article],
    recent_sources: dict[str, set[ArticleKey]],
    max_posts: int,
    network_limits: dict[str, int],
) -> str | None:
    if len(selections) > max_posts:
        return f"The plan exceeds the post limit of {max_posts}."
    if len(set(selections)) != len(selections):
        return "The plan contains a duplicate article and network selection."
    for selection in selections:
        if selection.network not in network_limits:
            return "The plan contains a network that is not enabled."
        if selection.article_id not in articles:
            return "The plan contains an unknown article ID."
        if article_key(articles[selection.article_id].url) in recent_sources[selection.network]:
            return f"The plan contains an article from recent {NETWORKS[selection.network].name} history."
    for network, count in Counter(item.network for item in selections).items():
        if count > network_limits[network]:
            return f"The plan exceeds the {NETWORKS[network].name} post limit of {network_limits[network]}."
    return None


def preview_posts(
    *, max_searches: int = DEFAULT_SEARCH_LIMIT, max_posts: int = DEFAULT_POST_LIMIT,
    network_limits: dict[str, int] | None = None,
    on_search: Callable[[int, tuple[tuple[str, Article], ...]], None] | None = None,
) -> PreviewResult:
    if max_searches < 1:
        raise ValueError("The search limit must be at least one.")
    if max_posts < 1:
        raise ValueError("The post limit must be at least one.")
    if network_limits is None:
        network_limits = dict.fromkeys(NETWORKS, DEFAULT_POST_LIMIT)
    if not network_limits or any(name not in NETWORKS or limit < 1 for name, limit in network_limits.items()):
        raise ValueError("Select known networks with positive post limits.")

    try:
        settings = news_settings()
        model = create_drafter()
        custom_voice = read_custom_voice()
        recent_posts = {network: load_recent_posts(network=network) for network in network_limits}
        recent_sources = {
            network: recent_article_keys(entries) for network, entries in recent_posts.items()
        }
    except RuntimeError as exc:
        return PreviewResult(0, str(exc), failed=True)

    def search(state: PreviewState) -> PreviewState:
        query = state["query"]
        queries = [*state["queries"], query]
        try:
            candidates = search_candidates(settings, query)
        except RuntimeError as exc:
            return {"result": PreviewResult(len(queries), str(exc), failed=True)}
        articles = _merge_articles(state["articles"], candidates)
        if on_search is not None:
            ids = {article_key(article.url): identifier for identifier, article in articles.items()}
            on_search(len(queries), tuple((ids[article_key(article.url)], article) for article in candidates))
        return {"queries": queries, "articles": articles}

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
                    "previously_posted_on": [
                        network for network, sources in recent_sources.items()
                        if article_key(article.url) in sources
                    ],
                }
                for identifier, article in articles.items()
            ],
            "queries": state["queries"],
            "searches_remaining": remaining,
            "max_posts": max_posts,
            "enabled_networks": {
                name: {"max_posts": limit, "guidance": NETWORKS[name].selection_guidance}
                for name, limit in network_limits.items()
            },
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
            reason = _plan_error(decision.selections, articles, recent_sources, max_posts, network_limits)
            if reason:
                return {"result": PreviewResult(searches, reason, failed=True)}
            if decision.selections:
                return {"selections": decision.selections}

        return {"result": PreviewResult(searches, "No suitable article to preview.")}

    def write_drafts(state: PreviewState) -> PreviewState:
        searches = len(state["queries"])
        drafts: list[DraftPreview] = []
        valid_posts: dict[str, list[dict[str, str]]] = {name: [] for name in network_limits}
        for selection in state["selections"]:
            article_id, network = selection.article_id, selection.network
            article = state["articles"][article_id]
            try:
                text = NETWORKS[network].writer(
                    article, drafter=model, recent_posts=recent_posts[network], custom_voice=custom_voice
                )
                if was_posted(text, valid_posts[network]):
                    raise RuntimeError("The draft repeats another draft in this run.")
            except NoSuitableStory as exc:
                drafts.append(DraftPreview(article_id, network, article, "skipped", reason=str(exc)))
            except RuntimeError as exc:
                drafts.append(DraftPreview(article_id, network, article, "failed", reason=str(exc)))
            else:
                valid_posts[network].append({"post": text})
                drafts.append(DraftPreview(article_id, network, article, "valid", text=text))

        ready = sum(map(len, valid_posts.values()))
        if ready == 0:
            reason = "No drafts are ready for preview."
        elif ready == 1:
            reason = "One draft is ready for preview."
        else:
            reason = f"{ready} drafts are ready for preview."
        failed = any(draft.status == "failed" for draft in drafts)
        return {"result": PreviewResult(searches, reason, drafts=tuple(drafts), failed=failed)}

    graph = StateGraph(PreviewState)
    graph.add_node("search", search)
    graph.add_node("decide", decide)
    graph.add_node("write_drafts", write_drafts)
    graph.add_edge(START, "search")
    graph.add_conditional_edges("search", _after_search)
    graph.add_conditional_edges("decide", _after_decision)
    graph.add_edge("write_drafts", END)

    initial = {"query": default_news_query(settings), "queries": [], "articles": {}}
    with tracing_context(enabled=False):
        state = graph.compile().invoke(initial, config={"recursion_limit": 2 * max_searches + 4})
        return state["result"]

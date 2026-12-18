from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context

from post_creation import get_top_ai_story, get_tweet
from post_creation.candidates import NoUsableArticles
from post_creation.drafting import NoSuitableStory


class PreviewState(TypedDict, total=False):
    stories: str
    draft: tuple[str, str] | None


def _search(_state: PreviewState) -> PreviewState:
    try:
        return {"stories": get_top_ai_story()}
    except NoUsableArticles:
        return {"draft": None}


def _after_search(state: PreviewState) -> Literal["write_draft", "__end__"]:
    return "write_draft" if "stories" in state else END


def _draft(state: PreviewState) -> PreviewState:
    try:
        return {"draft": get_tweet(state["stories"])}
    except NoSuitableStory:
        return {"draft": None}


def preview_x_post() -> tuple[str, str] | None:
    graph = StateGraph(PreviewState)
    graph.add_node("search", _search)
    graph.add_node("write_draft", _draft)
    graph.add_edge(START, "search")
    graph.add_conditional_edges("search", _after_search)
    graph.add_edge("write_draft", END)

    with tracing_context(enabled=False):
        return graph.compile().invoke({})["draft"]

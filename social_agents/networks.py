from dataclasses import dataclass
from typing import Protocol

from llm_proxy import LLMBackend
from news_proxy import Article
from post_creation.drafting import draft_linkedin_article, draft_selected_article


class DraftWriter(Protocol):
    def __call__(
        self, article: Article, *, drafter: LLMBackend,
        recent_posts: list[dict[str, str]], custom_voice: str,
    ) -> str: ...


@dataclass(frozen=True)
class EditorialProfile:
    name: str
    selection_guidance: str
    writer: DraftWriter


NETWORKS = {
    "x": EditorialProfile(
        "X",
        "Choose news with a source-backed implication or trade-off that supports a clear take "
        "in plain language. Skip stories that offer only a list of technical specs.",
        draft_selected_article,
    ),
    "linkedin": EditorialProfile(
        "LinkedIn", "Choose news with a practical implication for people working in the field.",
        draft_linkedin_article,
    ),
}

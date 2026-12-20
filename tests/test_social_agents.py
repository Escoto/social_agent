import io
import json
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr
from importlib.util import find_spec
from unittest.mock import patch
from urllib.error import HTTPError

from social_agents.__main__ import main
from tests.support import PublisherTestCase


_BODY = "Example Lab released a smaller model."
_SOURCE = "https://example.test/smaller-model"
_SECOND_BODY = "Example Lab tested a new chip for model training."
_SECOND_SOURCE = "https://example.test/ai-chip"
_LINKEDIN_BODY = (
    "What can smaller models change for teams with limited hardware?\n\n"
    "Example Lab's release gives teams a new model to evaluate on their existing devices."
)
_HISTORY_SOURCE = "https://example.test/older-model"
_NEWS = [{"title": _BODY, "url": _SOURCE}]
_SECOND_ARTICLE = {"title": _SECOND_BODY, "url": _SECOND_SOURCE}
_HISTORY = json.dumps({
    "date": "2020-01-01", "post": "Example Lab shipped a test tool.", "source_url": _HISTORY_SOURCE,
}) + "\n"


def _codex_response(payload: dict) -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(["codex"], 0, stdout=json.dumps(payload))


def _decision(
    action: str, *, query: str | None = None, article_ids: tuple[str, ...] = (),
    selections: tuple[tuple[str, str], ...] = (),
) -> subprocess.CompletedProcess:
    planned = [
        {"article_id": article_id, "network": network}
        for article_id, network in (selections or tuple((article_id, "x") for article_id in article_ids))
    ]
    return _codex_response({"action": action, "query": query, "selections": planned})


def _draft(**changes: object) -> subprocess.CompletedProcess:
    return _codex_response({
        "body": _BODY,
        "hashtags": ["#AI"],
        **changes,
    })


@unittest.skipUnless(find_spec("langgraph"), "Install the agent extra to run these tests.")
class SocialAgentTests(PublisherTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.history.write_text(_HISTORY, encoding="utf-8")
        self.addCleanup(self._check_history)
        self.errors = self.stack.enter_context(redirect_stderr(io.StringIO()))
        self.stack.enter_context(patch.object(sys, "argv", ["social_agents"]))
        self.write_profiles(NEWSAPI={"TOKEN": "example-news-token"})
        self.stack.enter_context(patch.dict(os.environ, {
            "X_POSTING_FREENEWS_API_TOKEN": "example-news-token",
            "X_POSTING_ACCESS_TOKEN": "example-x-token",
            "LINKEDIN_POSTING_ACCESS_TOKEN": "example-linkedin-token",
            "LINKEDIN_POSTING_AUTHOR_URN": "urn:li:person:Example",
            "LANGSMITH_TRACING": "true",
            "LANGSMITH_API_KEY": "example-tracing-token",
        }))
        self.stack.enter_context(patch("llm_proxy.backends.codex.shutil.which", return_value="codex"))
        self.news_call = self.stack.enter_context(patch("news_proxy.sources.freenews.urlopen"))
        self.codex_call = self.stack.enter_context(patch(
            "llm_proxy.backends.codex.subprocess.run", side_effect=AssertionError("Unexpected Codex call")
        ))

    def _check_history(self) -> None:
        self.assertEqual(self.history.read_text(encoding="utf-8"), _HISTORY)
        self.assertFalse(self.legacy_history.exists())

    def _return_news(self, *batches: list[dict[str, str]]) -> None:
        responses = []
        for articles in batches:
            envelope = {"result": {"structuredContent": {"results": articles}}}
            responses.append(io.BytesIO(json.dumps(envelope).encode("utf-8")))
        self.news_call.side_effect = responses

    def test_preview_uses_one_search_and_shows_the_validated_draft(self) -> None:
        repeated_summary = "  " + _BODY.upper().replace(" ", "  ") + "  "
        self._return_news([{**_NEWS[0], "description": repeated_summary}])
        self.codex_call.side_effect = [_decision("select", article_ids=("article-1",)), _draft()]

        self.assertEqual(main(), 0)

        self.news_call.assert_called_once()
        decision, draft = self.codex_call.call_args_list
        self.assertIn(
            f"Network: X\nDraft 1 (article-1)\n\nActual Note:\n{_BODY}\n\n"
            f"Source:\n{_SOURCE}\n\nPreview:\n{_BODY} #AI",
            self.output.getvalue(),
        )
        self.assertIn("Validation: Valid", self.output.getvalue())
        self.assertIn("Searches performed: 1", self.output.getvalue())
        self.assertNotIn(_SOURCE, decision.kwargs["input"])
        self.assertNotIn("Example Lab shipped a test tool.", decision.kwargs["input"])
        codex_options = draft.kwargs
        self.assertNotIn(_SOURCE, codex_options["input"])
        self.assertNotIn("example-news-token", codex_options["input"])
        self.assertNotIn("example-news-token", codex_options["env"].values())
        self.assertNotIn("X_POSTING_FREENEWS_API_TOKEN", codex_options["env"])
        self.assertNotIn("X_POSTING_ACCESS_TOKEN", codex_options["env"])
        self.assertNotIn("LINKEDIN_POSTING_ACCESS_TOKEN", codex_options["env"])
        self.assertNotIn("LINKEDIN_POSTING_AUTHOR_URN", codex_options["env"])
        self.assertNotIn("example-linkedin-token", decision.kwargs["input"])
        command = decision.args[0]
        self.assertIn("read-only", command)
        self.assertIn("shell_tool", command)
        self.assertIn('web_search="disabled"', command)

    def test_agent_reports_no_suitable_article_when_the_model_stops(self) -> None:
        voice = "## Topics to ignore\n- News about the example lab.\n"
        self.custom_voice.write_text(voice, encoding="utf-8")
        self._return_news(_NEWS)
        self.codex_call.side_effect = [_decision("stop")]
        self.assertEqual(main(), 0)
        self.news_call.assert_called_once()
        self.codex_call.assert_called_once()
        context = json.loads(self.codex_call.call_args.kwargs["input"])
        self.assertEqual(context["custom_voice"], voice.strip())
        self.assertEqual(
            self.output.getvalue(),
            f"Search 1 results (1 usable)\n  article-1  {_BODY} (example.test)\n    {_SOURCE}\n\n"
            "Searches performed: 1\nNo suitable article to preview.\n",
        )

    def test_x_preview_inserts_only_saved_mentions_and_keeps_other_first_names(self) -> None:
        self.profile_file.with_name("x_mentions.json").write_text(
            '{"Example Leader": "@exampleleader"}', encoding="utf-8"
        )
        self._return_news([{**_NEWS[0], "description": "Example Leader and Dana Smith released the model."}])
        self.codex_call.side_effect = [
            _decision("select", article_ids=("article-1",)),
            _draft(body="I'd try the model Example Leader and Dana just released."),
        ]

        self.assertEqual(main(), 0)
        self.assertIn("I'd try the model @exampleleader and Dana just released. #AI", self.output.getvalue())

    def test_empty_plan_stops_without_writing_a_draft(self) -> None:
        self._return_news(_NEWS)
        self.codex_call.side_effect = [_decision("select")]
        self.assertEqual(main(), 0)
        self.codex_call.assert_called_once()
        self.assertTrue(self.output.getvalue().endswith("Searches performed: 1\nNo suitable article to preview.\n"))

    def test_two_valid_drafts_use_only_their_own_source(self) -> None:
        voice = "## Writing voice\n- Use short sentences."
        self.custom_voice.write_text(voice, encoding="utf-8")
        self._return_news([*_NEWS, _SECOND_ARTICLE])
        self.codex_call.side_effect = [
            _decision("select", article_ids=("article-1", "article-2")),
            _draft(),
            _draft(body=_SECOND_BODY),
        ]
        self.assertEqual(main(), 0)
        self.news_call.assert_called_once()
        plan, first, second = [json.loads(call.kwargs["input"]) for call in self.codex_call.call_args_list]
        self.assertEqual(plan["max_posts"], 2)
        for context, title in ((first, _BODY), (second, _SECOND_BODY)):
            self.assertEqual(set(context), {"article", "custom_voice"})
            self.assertEqual(context["article"]["title"], title)
            self.assertNotIn("url", context["article"])
            self.assertEqual(context["custom_voice"], voice)
        output = self.output.getvalue()
        self.assertIn(f"Source:\n{_SOURCE}\n\nPreview:\n{_BODY} #AI", output)
        self.assertIn(f"Source:\n{_SECOND_SOURCE}\n\nPreview:\n{_SECOND_BODY} #AI", output)
        self.assertEqual(output.count("Validation: Valid"), 2)
        self.assertTrue(output.startswith("Search 1 results (2 usable)\n"))
        self.assertIn("Searches performed: 1\n2 drafts are ready for preview.\n\nNetwork: X\nDraft 1", output)

    def test_routes_two_articles_to_different_networks(self) -> None:
        summary = "The research team ran the tests on its own hardware."
        self._return_news([*_NEWS, {**_SECOND_ARTICLE, "description": summary}])
        self.codex_call.side_effect = [
            _decision("select", selections=(("article-1", "x"), ("article-2", "linkedin"))),
            _draft(),
            _codex_response({"body": _SECOND_BODY}),
        ]
        self.assertEqual(main(), 0)
        plan, x_writer, linkedin_writer = self.codex_call.call_args_list
        profiles = json.loads(plan.kwargs["input"])["enabled_networks"]
        self.assertEqual(set(profiles), {"x", "linkedin"})
        self.assertNotEqual(profiles["x"]["guidance"], profiles["linkedin"]["guidance"])
        self.assertIn("source-backed implication", profiles["x"]["guidance"])
        self.assertIn("Open with a short, direct statement of your take.", x_writer.args[0][-1])
        self.assertIn("Save questions for later", x_writer.args[0][-1])
        self.assertIn("what the reader gains beyond the headline", x_writer.args[0][-1])
        self.assertIn("Just read that Meta plans to", x_writer.args[0][-1])
        self.assertIn("#meta for Meta", x_writer.args[0][-1])
        self.assertIn("professional peers", linkedin_writer.args[0][-1])
        self.assertNotIn("#meta for Meta", linkedin_writer.args[0][-1])
        self.assertEqual(json.loads(linkedin_writer.kwargs["input"])["article"]["title"], _SECOND_BODY)
        self.assertIn(
            f"Network: LinkedIn\nDraft 2 (article-2)\n\nActual Note:\n{_SECOND_BODY}\n{summary}\n\n"
            f"Source:\n{_SECOND_SOURCE}\n\nPreview:\n{_SECOND_BODY}",
            self.output.getvalue(),
        )

    def test_same_article_can_have_a_separate_draft_for_each_network(self) -> None:
        self._return_news(_NEWS)
        self.codex_call.side_effect = [
            _decision("select", selections=(("article-1", "x"), ("article-1", "linkedin"))),
            _draft(),
            _codex_response({"body": _LINKEDIN_BODY}),
        ]
        self.assertEqual(main(), 0)
        output = self.output.getvalue()
        self.assertEqual(output.count(f"Source:\n{_SOURCE}"), 2)
        self.assertEqual(output.count("Validation: Valid"), 2)
        self.assertIn(f"Preview:\n{_BODY} #AI", output)
        self.assertIn(f"Preview:\n{_LINKEDIN_BODY}", output)

    def test_disabled_network_is_rejected(self) -> None:
        self._return_news(_NEWS)
        self.codex_call.side_effect = [
            _decision("select", selections=(("article-1", "linkedin"),)),
        ]
        with patch.object(sys, "argv", ["social_agents", "--networks", "x"]):
            self.assertEqual(main(), 1)
        self.codex_call.assert_called_once()
        self.assertIn("network that is not enabled", self.errors.getvalue())

    def test_network_post_limit_applies_within_total_limit(self) -> None:
        self._return_news([*_NEWS, _SECOND_ARTICLE])
        self.codex_call.side_effect = [
            _decision("select", selections=(("article-1", "linkedin"), ("article-2", "linkedin"))),
        ]
        with patch.object(sys, "argv", ["social_agents", "--max-linkedin-posts", "1"]):
            self.assertEqual(main(), 1)
        self.codex_call.assert_called_once()
        self.assertIn("The plan exceeds the LinkedIn post limit of 1.", self.errors.getvalue())

    def test_duplicate_selection_is_rejected_before_drafting(self) -> None:
        self._return_news(_NEWS)
        self.codex_call.side_effect = [_decision("select", article_ids=("article-1", "article-1"))]
        self.assertEqual(main(), 1)
        self.codex_call.assert_called_once()
        self.assertIn("The plan contains a duplicate article and network selection.", self.errors.getvalue())

    def test_excessive_plan_is_rejected_before_drafting(self) -> None:
        third = {"title": "Example Lab shared a benchmark.", "url": "https://example.test/benchmark"}
        self._return_news([*_NEWS, _SECOND_ARTICLE, third])
        self.codex_call.side_effect = [
            _decision("select", article_ids=("article-1", "article-2", "article-3"))
        ]
        self.assertEqual(main(), 1)
        self.codex_call.assert_called_once()
        self.assertIn("The plan exceeds the post limit of 2.", self.errors.getvalue())

    def test_explicit_post_limit_controls_the_plan(self) -> None:
        self._return_news([*_NEWS, _SECOND_ARTICLE])
        self.codex_call.side_effect = [_decision("select", article_ids=("article-1", "article-2"))]
        with patch.object(sys, "argv", ["social_agents", "--max-posts", "1"]):
            self.assertEqual(main(), 1)
        self.codex_call.assert_called_once()
        self.assertIn("The plan exceeds the post limit of 1.", self.errors.getvalue())

    def test_recent_x_source_is_rejected_before_drafting(self) -> None:
        self._return_news([{"title": "Repeat item", "url": f"{_HISTORY_SOURCE}?utm_source=feed"}])
        self.codex_call.side_effect = [_decision("select", article_ids=("article-1",))]
        self.assertEqual(main(), 1)
        self.codex_call.assert_called_once()
        context = json.loads(self.codex_call.call_args.kwargs["input"])
        self.assertEqual(context["articles"][0]["previously_posted_on"], ["x"])
        self.assertIn("The plan contains an article from recent X history.", self.errors.getvalue())

    def test_recent_x_source_is_still_available_for_linkedin(self) -> None:
        self._return_news([{"title": _BODY, "url": _HISTORY_SOURCE}])
        self.codex_call.side_effect = [
            _decision("select", selections=(("article-1", "linkedin"),)),
            _codex_response({"body": _LINKEDIN_BODY}),
        ]
        self.assertEqual(main(), 0)
        self.assertIn("Validation: Valid", self.output.getvalue())

    def test_one_invalid_draft_does_not_discard_the_valid_draft(self) -> None:
        self._return_news([*_NEWS, _SECOND_ARTICLE])
        self.codex_call.side_effect = [
            _decision("select", article_ids=("article-1", "article-2")),
            _draft(body=f"{_BODY} {_SOURCE}"),
            _draft(body=_SECOND_BODY),
        ]
        self.assertEqual(main(), 1)
        self.assertEqual(self.codex_call.call_count, 3)
        output = self.output.getvalue()
        self.assertIn(f"Source:\n{_SOURCE}\n\nValidation: Failed", output)
        self.assertIn("The drafting backend returned an invalid post body.", output)
        self.assertNotIn(f"Preview:\n{_BODY}", output)
        self.assertIn(f"Source:\n{_SECOND_SOURCE}\n\nPreview:\n{_SECOND_BODY} #AI", output)
        self.assertIn("One draft is ready for preview.", self.errors.getvalue())

    def test_repeated_post_text_is_rejected_within_the_run(self) -> None:
        self._return_news([*_NEWS, _SECOND_ARTICLE])
        self.codex_call.side_effect = [
            _decision("select", article_ids=("article-1", "article-2")),
            _draft(),
            _draft(hashtags=["#Models"]),
        ]
        self.assertEqual(main(), 1)
        output = self.output.getvalue()
        self.assertEqual(output.count("Validation: Valid"), 1)
        self.assertIn("The draft repeats another draft in this run.", output)

    def test_recent_post_text_is_checked_without_sending_history_to_the_writer(self) -> None:
        self._return_news(_NEWS)
        recent_text = json.loads(_HISTORY)["post"]
        self.codex_call.side_effect = [
            _decision("select", article_ids=("article-1",)),
            _draft(body=recent_text),
        ]
        self.assertEqual(main(), 1)
        writer_input = self.codex_call.call_args.kwargs["input"]
        self.assertNotIn(recent_text, writer_input)
        self.assertIn("The draft repeats a recent post.", self.output.getvalue())

    def test_agent_repairs_invalid_hashtags_without_changing_the_draft(self) -> None:
        self._return_news(_NEWS)
        self.codex_call.side_effect = [
            _decision("select", article_ids=("article-1",)),
            _draft(hashtags=[]),
            _codex_response({"hashtags": ["#Models"]}),
        ]
        self.assertEqual(main(), 0)
        repair_input = json.loads(self.codex_call.call_args.kwargs["input"])
        self.assertIn("#meta for Meta", self.codex_call.call_args.args[0][-1])
        self.assertEqual(set(repair_input), {"draft", "max_hashtag_characters"})
        self.assertEqual(repair_input["draft"], _BODY)
        self.assertIn(f"Source:\n{_SOURCE}\n\nPreview:\n{_BODY} #Models", self.output.getvalue())

    def test_empty_search_can_lead_to_another_search(self) -> None:
        self._return_news([], _NEWS)
        self.codex_call.side_effect = [
            _decision("search", query="smaller AI models"),
            _decision("select", article_ids=("article-1",)),
            _draft(),
        ]
        self.assertEqual(main(), 0)
        self.assertEqual(self.news_call.call_count, 2)
        first_context = json.loads(self.codex_call.call_args_list[0].kwargs["input"])
        self.assertEqual(first_context["articles"], [])
        self.assertIn("Searches performed: 2", self.output.getvalue())

    def test_second_search_preserves_ids_and_original_source_url(self) -> None:
        self._return_news(_NEWS, [
            {"title": "Repeat item", "url": f"{_SOURCE}?utm_source=feed"},
            {"title": "Example Lab updated a chip.", "url": "https://example.test/ai-chip"},
        ])
        self.codex_call.side_effect = [
            _decision("search", query="AI chips"),
            _decision("select", article_ids=("article-1",)),
            _draft(),
        ]
        self.assertEqual(main(), 0)

        self.assertEqual(self.news_call.call_count, 2)
        second_request = self.news_call.call_args.args[0]
        arguments = json.loads(second_request.data)["params"]["arguments"]
        self.assertEqual(arguments["q"], "AI chips")
        first, second, draft = (json.loads(call.kwargs["input"]) for call in self.codex_call.call_args_list)
        self.assertEqual([article["article_id"] for article in first["articles"]], ["article-1"])
        self.assertEqual([article["article_id"] for article in second["articles"]], ["article-1", "article-2"])
        self.assertEqual(first["articles"][0], second["articles"][0])
        self.assertEqual(draft["article"]["title"], _BODY)
        output = self.output.getvalue()
        self.assertIn("Search 2 results (2 usable)\n  article-1  Repeat item (example.test)", output)
        self.assertIn("  article-2  Example Lab updated a chip. (example.test)", output)
        self.assertIn(f"Source:\n{_SOURCE}\n", output)

    def test_agent_stops_after_three_searches_when_a_fourth_is_requested(self) -> None:
        self._return_news(_NEWS, [], [])
        self.codex_call.side_effect = [
            _decision("search", query="AI models"),
            _decision("search", query="AI research"),
            _decision("search", query="AI hardware"),
        ]
        self.assertEqual(main(), 0)
        self.assertEqual(self.news_call.call_count, 3)
        self.assertEqual(self.codex_call.call_count, 3)
        remaining = [
            json.loads(call.kwargs["input"])["searches_remaining"]
            for call in self.codex_call.call_args_list
        ]
        self.assertEqual(remaining, [2, 1, 0])
        self.assertTrue(self.output.getvalue().endswith(
            "Search 3 results (0 usable)\n\nSearches performed: 3\nThe search limit was reached.\n"
        ))

    def test_agent_can_select_an_article_after_the_last_allowed_search(self) -> None:
        self._return_news(_NEWS)
        self.codex_call.side_effect = [_decision("select", article_ids=("article-1",)), _draft()]
        with patch.object(sys, "argv", ["social_agents", "--max-searches", "1"]):
            self.assertEqual(main(), 0)
        self.news_call.assert_called_once()
        first = json.loads(self.codex_call.call_args_list[0].kwargs["input"])
        self.assertEqual(first["searches_remaining"], 0)
        self.assertIn("One draft is ready for preview.", self.output.getvalue())

    def test_repeat_query_is_rejected_before_it_reaches_the_news_provider(self) -> None:
        self._return_news(_NEWS)
        self.codex_call.side_effect = [_decision("search", query="  ai  ")]
        self.assertEqual(main(), 1)
        self.news_call.assert_called_once()
        self.codex_call.assert_called_once()
        self.assertIn("The model requested a repeat search.", self.errors.getvalue())

    def test_unknown_article_id_is_rejected_before_drafting(self) -> None:
        self._return_news(_NEWS)
        self.codex_call.side_effect = [_decision("select", article_ids=("article-9",))]
        self.assertEqual(main(), 1)
        self.news_call.assert_called_once()
        self.codex_call.assert_called_once()
        self.assertIn("The plan contains an unknown article ID.", self.errors.getvalue())

    def test_disallowed_decisions_are_rejected(self) -> None:
        cases = [
            (_decision("publish", article_ids=("article-1",)), "invalid agent decision"),
            (_decision("stop", query="AI"), "invalid agent decision"),
            (_codex_response({"action": "stop"}), "invalid agent decision"),
            (_decision("search", query=_SOURCE), "invalid news query"),
        ]
        for response, error in cases:
            with self.subTest(error=error):
                self._return_news(_NEWS)
                self.codex_call.side_effect = [response]
                self.news_call.reset_mock()
                self.codex_call.reset_mock()
                self.errors.seek(0)
                self.errors.truncate(0)
                self.assertEqual(main(), 1)
                self.news_call.assert_called_once()
                self.codex_call.assert_called_once()
                self.assertIn(error, self.errors.getvalue())

    def test_news_error_returns_failure_before_drafting(self) -> None:
        self.news_call.side_effect = HTTPError("https://example.test/news", 429, "Rate limit", {}, None)
        self.assertEqual(main(), 1)
        self.news_call.assert_called_once()
        self.codex_call.assert_not_called()
        self.assertIn("HTTP 429", self.errors.getvalue())
        self.assertIn("Searches performed: 1", self.errors.getvalue())
        self.assertEqual(self.output.getvalue(), "")

    def test_model_error_returns_failure(self) -> None:
        self._return_news(_NEWS)
        self.codex_call.side_effect = [subprocess.CompletedProcess(["codex"], 1)]
        self.assertEqual(main(), 1)
        self.news_call.assert_called_once()
        self.codex_call.assert_called_once()
        self.assertIn("Codex CLI exited with code 1", self.errors.getvalue())
        self.assertIn("Search 1 results (1 usable)", self.output.getvalue())
        self.assertNotIn("Preview:", self.output.getvalue())

    def test_invalid_draft_returns_failure(self) -> None:
        self._return_news(_NEWS)
        self.codex_call.side_effect = [_decision("select", article_ids=("article-1",)), _draft(source_number=2)]
        self.assertEqual(main(), 1)
        self.assertIn("The drafting backend returned an invalid draft.", self.output.getvalue())
        self.assertIn(f"Source:\n{_SOURCE}\n\nValidation: Failed", self.output.getvalue())
        self.assertNotIn("Preview:", self.output.getvalue())

    def test_cancel_stops_the_agent(self) -> None:
        self.news_call.side_effect = KeyboardInterrupt
        self.assertEqual(main(), 130)
        self.news_call.assert_called_once()
        self.codex_call.assert_not_called()
        self.assertEqual(self.errors.getvalue(), "Canceled.\n")

    def test_publish_requires_a_terminal_before_starting_the_agent(self) -> None:
        with patch.object(sys, "argv", ["social_agents", "--publish"]):
            self.assertEqual(main(), 1)
        self.news_call.assert_not_called()
        self.codex_call.assert_not_called()
        self.assertIn("Publishing requires an interactive terminal.", self.errors.getvalue())

    def test_linkedin_requires_its_own_approval_in_publish_mode(self) -> None:
        self._return_news(_NEWS)
        self.codex_call.side_effect = [
            _decision("select", selections=(("article-1", "linkedin"),)),
            _codex_response({"body": _LINKEDIN_BODY}),
        ]
        with (
            patch.object(sys, "argv", ["social_agents", "--publish", "--networks", "x", "linkedin"]),
            patch.object(sys.stdin, "isatty", return_value=True),
            patch.object(sys.stdout, "isatty", return_value=True),
            patch("social_agents.publishing._approve_draft", return_value=False) as approve,
            patch("social_agents.publishing._send_approved_draft") as send,
        ):
            self.assertEqual(main(), 0)
        approve.assert_called_once_with("linkedin")
        send.assert_not_called()
        self.assertIn("Draft 1 (LinkedIn): Declined", self.output.getvalue())

    def test_decline_and_interrupt_skip_remaining_drafts_without_sending(self) -> None:
        self._return_news([*_NEWS, _SECOND_ARTICLE])
        self.codex_call.side_effect = [
            _decision("select", article_ids=("article-1", "article-2")),
            _draft(),
            _draft(body=_SECOND_BODY),
        ]
        with (
            patch.object(sys, "argv", ["social_agents", "--publish"]),
            patch.object(sys.stdin, "isatty", return_value=True),
            patch.object(sys.stdout, "isatty", return_value=True),
            patch("social_agents.publishing._approve_draft", side_effect=[False, EOFError]),
            patch("social_agents.publishing._send_approved_draft") as send,
        ):
            self.assertEqual(main(), 130)
        send.assert_not_called()
        output = self.output.getvalue()
        self.assertTrue(output.startswith(
            "Searches performed: 1\n2 drafts are ready for preview.\n\nNetwork: X"
        ))
        self.assertEqual(output.count("2 drafts are ready for preview."), 1)
        self.assertIn("Network: X\nDraft 1 (article-1)\n\nActual Note:", output)
        self.assertIn(f"Preview:\n{_BODY} #AI", output)
        self.assertIn(_SOURCE, output)
        self.assertIn("Declined. The draft was skipped.", output)
        self.assertIn("Canceled. The remaining drafts were skipped.", self.errors.getvalue())

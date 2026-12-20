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
_HISTORY_SOURCE = "https://example.test/older-model"
_NEWS = [{"title": _BODY, "url": _SOURCE}]
_SECOND_ARTICLE = {"title": _SECOND_BODY, "url": _SECOND_SOURCE}
_HISTORY = json.dumps({
    "date": "2020-01-01", "post": "Example Lab shipped a test tool.", "source_url": _HISTORY_SOURCE,
}) + "\n"


def _codex_response(payload: dict) -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(["codex"], 0, stdout=json.dumps(payload))


def _decision(
    action: str, *, query: str | None = None, article_ids: tuple[str, ...] = ()
) -> subprocess.CompletedProcess:
    return _codex_response({"action": action, "query": query, "article_ids": article_ids})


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
        self.stack.enter_context(patch.dict(os.environ, {
            "X_POSTING_FREENEWS_API_TOKEN": "example-news-token",
            "X_POSTING_ACCESS_TOKEN": "example-x-token",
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
        self._return_news(_NEWS)
        self.codex_call.side_effect = [_decision("select", article_ids=("article-1",)), _draft()]

        self.assertEqual(main(), 0)

        self.news_call.assert_called_once()
        decision, draft = self.codex_call.call_args_list
        self.assertIn(f"Preview:\n{_BODY} #AI\n\nArticle source:\n{_SOURCE}", self.output.getvalue())
        self.assertIn("Validation: Valid", self.output.getvalue())
        self.assertIn("Searches performed: 1", self.output.getvalue())
        self.assertNotIn(_SOURCE, decision.kwargs["input"])
        self.assertNotIn("Example Lab shipped a test tool.", decision.kwargs["input"])
        codex_options = draft.kwargs
        self.assertNotIn(_SOURCE, codex_options["input"])
        self.assertNotIn("example-news-token", codex_options["input"])
        self.assertNotIn("X_POSTING_FREENEWS_API_TOKEN", codex_options["env"])
        self.assertNotIn("X_POSTING_ACCESS_TOKEN", codex_options["env"])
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
        self.assertEqual(self.output.getvalue(), "Searches performed: 1\nNo suitable article to preview.\n")

    def test_empty_plan_stops_without_writing_a_draft(self) -> None:
        self._return_news(_NEWS)
        self.codex_call.side_effect = [_decision("select")]
        self.assertEqual(main(), 0)
        self.codex_call.assert_called_once()
        self.assertEqual(self.output.getvalue(), "Searches performed: 1\nNo suitable article to preview.\n")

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
        self.assertIn(f"Preview:\n{_BODY} #AI\n\nArticle source:\n{_SOURCE}", output)
        self.assertIn(f"Preview:\n{_SECOND_BODY} #AI\n\nArticle source:\n{_SECOND_SOURCE}", output)
        self.assertEqual(output.count("Validation: Valid"), 2)
        self.assertTrue(output.startswith(
            "Searches performed: 1\n2 drafts are ready for preview.\n\nDraft 1"
        ))

    def test_duplicate_selection_is_rejected_before_drafting(self) -> None:
        self._return_news(_NEWS)
        self.codex_call.side_effect = [_decision("select", article_ids=("article-1", "article-1"))]
        self.assertEqual(main(), 1)
        self.codex_call.assert_called_once()
        self.assertIn("The plan contains a duplicate article ID.", self.errors.getvalue())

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
        self.assertTrue(context["articles"][0]["previously_posted"])
        self.assertIn("The plan contains an article from recent X history.", self.errors.getvalue())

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
        self.assertIn(f"Article source:\n{_SOURCE}\nValidation: Failed", output)
        self.assertIn("The drafting backend returned an invalid post body.", output)
        self.assertNotIn(f"Preview:\n{_BODY}", output)
        self.assertIn(f"Preview:\n{_SECOND_BODY} #AI\n\nArticle source:\n{_SECOND_SOURCE}", output)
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
        self.assertEqual(set(repair_input), {"draft", "max_hashtag_characters"})
        self.assertEqual(repair_input["draft"], _BODY)
        self.assertIn(f"Preview:\n{_BODY} #Models\n\nArticle source:\n{_SOURCE}", self.output.getvalue())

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
        self.assertIn(f"Article source:\n{_SOURCE}\n", self.output.getvalue())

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
        self.assertEqual(self.output.getvalue(), "Searches performed: 3\nThe search limit was reached.\n")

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
        self.assertEqual(self.output.getvalue(), "")

    def test_invalid_draft_returns_failure(self) -> None:
        self._return_news(_NEWS)
        self.codex_call.side_effect = [_decision("select", article_ids=("article-1",)), _draft(source_number=2)]
        self.assertEqual(main(), 1)
        self.assertIn("The drafting backend returned an invalid draft.", self.output.getvalue())
        self.assertIn(f"Article source:\n{_SOURCE}\nValidation: Failed", self.output.getvalue())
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
        self.assertIn(f"Network: X\nDraft 1 (article-1)\nPreview:\n{_BODY} #AI", output)
        self.assertIn(_SOURCE, output)
        self.assertIn("Declined. The draft was skipped.", output)
        self.assertIn("Canceled. The remaining drafts were skipped.", self.errors.getvalue())

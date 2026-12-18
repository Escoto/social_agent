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
_NEWS = [{"title": _BODY, "url": _SOURCE}]
_HISTORY = '{"date": "2020-01-01", "post": "Example Lab shipped a test tool."}\n'


def _codex_response(payload: dict) -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(["codex"], 0, stdout=json.dumps(payload))


def _decision(
    action: str, *, query: str | None = None, article_id: str | None = None
) -> subprocess.CompletedProcess:
    return _codex_response({"action": action, "query": query, "article_id": article_id})


def _draft(**changes: object) -> subprocess.CompletedProcess:
    return _codex_response({
        "body": _BODY,
        "source_number": 1,
        "hashtags": ["#AI"],
        "revisit_reason": None,
        "skip_reason": None,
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
        self.codex_call.side_effect = [_decision("select", article_id="article-1"), _draft()]

        self.assertEqual(main(), 0)

        self.news_call.assert_called_once()
        decision, draft = self.codex_call.call_args_list
        self.assertIn(f"Preview:\n{_BODY} #AI\n\nArticle source:\n{_SOURCE}", self.output.getvalue())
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

    def test_empty_search_can_lead_to_another_search(self) -> None:
        self._return_news([], _NEWS)
        self.codex_call.side_effect = [
            _decision("search", query="smaller AI models"),
            _decision("select", article_id="article-1"),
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
            _decision("select", article_id="article-1"),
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
        self.assertEqual([article["title"] for article in draft["articles"]], [_BODY])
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
        self.codex_call.side_effect = [_decision("select", article_id="article-1"), _draft()]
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
        self.codex_call.side_effect = [_decision("select", article_id="article-9")]
        self.assertEqual(main(), 1)
        self.news_call.assert_called_once()
        self.codex_call.assert_called_once()
        self.assertIn("The model selected an unknown article ID.", self.errors.getvalue())

    def test_disallowed_decisions_are_rejected(self) -> None:
        cases = [
            (_decision("publish", article_id="article-1"), "invalid agent decision"),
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
        self.codex_call.side_effect = [_decision("select", article_id="article-1"), _draft(source_number=2)]
        self.assertEqual(main(), 1)
        self.assertIn("outside the article list", self.errors.getvalue())
        self.assertEqual(self.output.getvalue(), "")

    def test_cancel_stops_the_agent(self) -> None:
        self.news_call.side_effect = KeyboardInterrupt
        self.assertEqual(main(), 130)
        self.news_call.assert_called_once()
        self.codex_call.assert_not_called()
        self.assertEqual(self.errors.getvalue(), "Canceled.\n")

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

    def _return_news(self, articles: list[dict[str, str]]) -> None:
        envelope = {"result": {"structuredContent": {"results": articles}}}
        self.news_call.side_effect = [io.BytesIO(json.dumps(envelope).encode("utf-8"))]

    def _return_draft(self, **changes: object) -> None:
        draft = {
            "body": _BODY,
            "source_number": 1,
            "hashtags": ["#AI"],
            "revisit_reason": None,
            "skip_reason": None,
            **changes,
        }
        self.codex_call.side_effect = [
            subprocess.CompletedProcess(["codex"], 0, stdout=json.dumps(draft))
        ]

    def test_preview_uses_one_search_and_shows_the_validated_draft(self) -> None:
        self._return_news(_NEWS)
        self._return_draft()

        self.assertEqual(main(), 0)

        self.news_call.assert_called_once()
        self.codex_call.assert_called_once()
        self.assertIn(f"Preview:\n{_BODY} #AI\n\nArticle source:\n{_SOURCE}", self.output.getvalue())
        codex_options = self.codex_call.call_args.kwargs
        self.assertNotIn(_SOURCE, codex_options["input"])
        self.assertNotIn("example-news-token", codex_options["input"])
        self.assertNotIn("X_POSTING_FREENEWS_API_TOKEN", codex_options["env"])
        self.assertNotIn("X_POSTING_ACCESS_TOKEN", codex_options["env"])
        command = self.codex_call.call_args.args[0]
        self.assertIn("read-only", command)
        self.assertIn("shell_tool", command)
        self.assertIn('web_search="disabled"', command)

    def test_agent_reports_no_suitable_article_when_the_model_skips(self) -> None:
        self._return_news(_NEWS)
        self._return_draft(body=None, source_number=None, skip_reason="Example model explanation.")
        self.assertEqual(main(), 0)
        self.news_call.assert_called_once()
        self.codex_call.assert_called_once()
        self.assertEqual(self.output.getvalue(), "No suitable article to preview.\n")

    def test_empty_search_ends_before_drafting(self) -> None:
        self._return_news([])
        self.assertEqual(main(), 0)
        self.news_call.assert_called_once()
        self.codex_call.assert_not_called()
        self.assertEqual(self.output.getvalue(), "No suitable article to preview.\n")

    def test_news_error_returns_failure_before_drafting(self) -> None:
        self.news_call.side_effect = HTTPError("https://example.test/news", 429, "Rate limit", {}, None)
        self.assertEqual(main(), 1)
        self.news_call.assert_called_once()
        self.codex_call.assert_not_called()
        self.assertIn("HTTP 429", self.errors.getvalue())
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
        self._return_draft(source_number=2)
        self.assertEqual(main(), 1)
        self.assertIn("outside the article list", self.errors.getvalue())
        self.assertEqual(self.output.getvalue(), "")

    def test_cancel_stops_the_agent(self) -> None:
        self.news_call.side_effect = KeyboardInterrupt
        self.assertEqual(main(), 130)
        self.news_call.assert_called_once()
        self.codex_call.assert_not_called()
        self.assertEqual(self.errors.getvalue(), "Canceled.\n")

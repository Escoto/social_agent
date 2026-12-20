import io
import json
import os
import subprocess
import sys
from unittest.mock import patch
from urllib.error import HTTPError

from llm_proxy import GenerationError
from news_proxy import NewsError
from post_creation import get_tweet
from post_creation.__main__ import main as preview
from post_creation.prompts import CUSTOM_VOICE_INSTRUCTIONS, DRAFT_INSTRUCTIONS
from tests.support import PublisherTestCase


_BODY = "Example Lab released a smaller model."
_SOURCE = "https://example.test/smaller-model"
_STORIES = json.dumps([{"source_number": 1, "url": _SOURCE, "title": _BODY}])


def _codex_output(stdout: str) -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(["codex"], 0, stdout=stdout)


def _draft(**changes: object) -> subprocess.CompletedProcess:
    return _codex_output(json.dumps({
        "body": _BODY,
        "source_number": 1,
        "hashtags": ["#AI"],
        "revisit_reason": None,
        "skip_reason": None,
        **changes,
    }))


class PostCreationTests(PublisherTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.write_profiles(NEWSAPI={"TOKEN": "example-news-token"})
        self.stack.enter_context(patch.object(sys, "argv", ["post_creation"]))
        self.stack.enter_context(patch("llm_proxy.backends.codex.shutil.which", return_value="codex"))
        self.news_call = self.stack.enter_context(patch(
            "news_proxy.sources.freenews.urlopen", side_effect=AssertionError("Unexpected news call")
        ))
        self.codex_call = self.stack.enter_context(patch(
            "llm_proxy.backends.codex.subprocess.run", side_effect=AssertionError("Unexpected Codex call")
        ))

    def test_preview_uses_the_selected_article_and_keeps_history_empty(self) -> None:
        articles = [
            {"title": "Invalid source", "url": "ftp://example.test/invalid"},
            {"title": "Example University tested a chip.", "url": "https://example.test/chip"},
            {"title": _BODY, "url": _SOURCE},
        ]
        envelope = {"result": {"structuredContent": {"data": {"results": articles}}}}
        self.news_call.side_effect = [io.BytesIO(json.dumps(envelope).encode("utf-8"))]
        self.codex_call.side_effect = [_draft(source_number=2)]

        preview()

        self.news_call.assert_called_once()
        self.codex_call.assert_called_once()
        request = self.news_call.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer example-news-token")
        self.assertEqual(json.loads(request.data)["params"]["arguments"]["q"], "AI")
        context = json.loads(self.codex_call.call_args.kwargs["input"])
        self.assertEqual(
            [(item["source_number"], item["title"]) for item in context["articles"]],
            [(1, articles[1]["title"]), (2, _BODY)],
        )
        self.assertTrue(all("url" not in item for item in context["articles"]))
        self.assertNotIn("custom_voice", context)
        self.assertEqual(self.codex_call.call_args.args[0][-1], DRAFT_INSTRUCTIONS)
        self.assertNotIn("example-news-token", self.codex_call.call_args.kwargs["env"].values())
        self.assertNotIn("example-news-token", self.codex_call.call_args.kwargs["input"])
        self.assertNotIn("example-news-token", self.output.getvalue())
        self.assertIn(f"Preview:\n{_BODY} #AI\n\nArticle source:\n{_SOURCE}", self.output.getvalue())
        self.assertFalse(self.history.exists())
        self.assertFalse(self.legacy_history.exists())

    def test_preview_requires_profile_even_with_an_old_environment_token(self) -> None:
        self.profile_file.unlink()
        with patch.dict(os.environ, {"X_POSTING_FREENEWS_API_TOKEN": "unused-legacy-token"}):
            with self.assertRaisesRegex(RuntimeError, r"Create ~/social_agent/\.social_agent with a \[NEWSAPI\] section"):
                preview()
        self.news_call.assert_not_called()
        self.codex_call.assert_not_called()

    def test_invalid_model_output_stops_drafting(self) -> None:
        cases = (
            (_codex_output("Invalid JSON"), GenerationError, "returned invalid JSON"),
            (_draft(source_number=2), RuntimeError, "outside the article list"),
            (_draft(body=f"{_BODY} {_SOURCE}"), RuntimeError, "invalid post body"),
            (_draft(body="Ask @unconfirmed about the model."), RuntimeError, "invalid post body"),
        )
        for result, error, message in cases:
            with self.subTest(message=message):
                self.codex_call.reset_mock()
                self.codex_call.side_effect = [result]
                with self.assertRaisesRegex(error, message):
                    get_tweet(_STORIES)
                self.codex_call.assert_called_once()
        self.assertFalse(self.history.exists())

    def test_only_mentions_people_named_in_the_selected_article(self) -> None:
        self.profile_file.with_name("x_mentions.json").write_text(json.dumps({
            "Example Person": "@exampleperson", "Another Person": "@anotherperson",
        }), encoding="utf-8")
        stories = json.dumps([
            {"title": "Another Person published a report", "url": "https://example.test/other"},
            {"title": "Example Person released a model", "url": _SOURCE},
        ])
        self.codex_call.side_effect = [_draft(source_number=2, body="Example Person shared the results with Another Person.")]

        self.assertEqual(get_tweet(stories), ("Example (@exampleperson) shared the results with Another Person. #AI", _SOURCE))
        draft_input = json.loads(self.codex_call.call_args.kwargs["input"])
        self.assertEqual(draft_input["articles"][1]["x_mention_names"], ["Example Person"])
        self.assertNotIn("@exampleperson", self.codex_call.call_args.kwargs["input"])

    def test_hashtag_retry_keeps_text_and_source(self) -> None:
        self.codex_call.side_effect = [
            _draft(hashtags=["AI"]),
            _codex_output(json.dumps({"hashtags": ["#Models"]})),
        ]

        self.assertEqual(get_tweet(_STORIES), (f"{_BODY} #Models", _SOURCE))

        _, retry = self.codex_call.call_args_list
        self.assertEqual(json.loads(retry.kwargs["input"]), {
            "draft": _BODY,
            "max_hashtag_characters": 280 - len(_BODY) - 1,
        })

    def test_invalid_hashtag_retry_stops_drafting(self) -> None:
        self.codex_call.side_effect = [
            _draft(hashtags=[]),
            _codex_output(json.dumps({"hashtags": ["#AI", "#ai"]})),
        ]
        with self.assertRaisesRegex(RuntimeError, "hashtag retry did not return valid tags"):
            get_tweet(_STORIES)
        self.assertEqual(self.codex_call.call_count, 2)

    def test_custom_voice_applies_only_to_the_first_drafting_request(self) -> None:
        voice = (
            "## Topics to ignore\n- Repeat reports of the example chip release.\n\n"
            "## Topics to favor\n- Model efficiency.\n\n"
            "## Writing voice\n- Use short sentences.\n"
        )
        self.custom_voice.write_text(voice, encoding="utf-8")
        self.codex_call.side_effect = [
            _draft(hashtags=[]),
            _codex_output(json.dumps({"hashtags": ["#AI"]})),
        ]

        self.assertEqual(get_tweet(_STORIES), (f"{_BODY} #AI", _SOURCE))

        first, retry = self.codex_call.call_args_list
        self.assertEqual(json.loads(first.kwargs["input"])["custom_voice"], voice.strip())
        self.assertIn(CUSTOM_VOICE_INSTRUCTIONS, first.args[0][-1])
        self.assertNotIn("custom_voice", json.loads(retry.kwargs["input"]))
        self.assertNotIn(CUSTOM_VOICE_INSTRUCTIONS, retry.args[0][-1])

    def test_drafting_rejects_text_from_recent_history(self) -> None:
        old_post = {"date": "2020-01-01", "post": f"{_BODY} #Models"}
        self.history.write_text(json.dumps(old_post) + "\n", encoding="utf-8")
        self.codex_call.side_effect = [_draft()]

        with self.assertRaisesRegex(RuntimeError, "draft repeats a recent post"):
            get_tweet(_STORIES)

        self.codex_call.assert_called_once()
        self.assertEqual(self.history.read_text(encoding="utf-8"), json.dumps(old_post) + "\n")

    def test_drafting_rejects_a_recent_article_without_a_new_angle(self) -> None:
        old_post = {"date": "2020-01-01", "post": f"Earlier example about this model. {_SOURCE}"}
        self.legacy_history.write_text(json.dumps({"posts": [old_post]}), encoding="utf-8")
        self.codex_call.side_effect = [_draft()]

        with self.assertRaisesRegex(RuntimeError, "repeats a recent article"):
            get_tweet(_STORIES)

        context = json.loads(self.codex_call.call_args.kwargs["input"])
        self.assertTrue(context["articles"][0]["previously_posted"])
        self.assertFalse(self.history.exists())

    def test_news_error_stops_preview_before_drafting(self) -> None:
        self.news_call.side_effect = HTTPError(
            "https://example.test/news", 429, "Rate limit", {}, None
        )
        with self.assertRaisesRegex(NewsError, "Free News API returned HTTP 429"):
            preview()
        self.news_call.assert_called_once()
        self.codex_call.assert_not_called()
        self.assertFalse(self.history.exists())

    def test_codex_timeout_reports_a_generation_error(self) -> None:
        self.codex_call.side_effect = subprocess.TimeoutExpired(["codex"], timeout=120)
        with self.assertRaisesRegex(GenerationError, "Codex CLI timed out"):
            get_tweet(_STORIES)
        self.codex_call.assert_called_once()
        self.assertFalse(self.history.exists())

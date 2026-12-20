import io
import json
from contextlib import redirect_stderr
from types import SimpleNamespace
from unittest.mock import patch

from requests import Response
from requests.exceptions import ReadTimeout

import post_history
from news_proxy import Article
from social_agents.publishing import PublishBatch
from tests.support import PublisherTestCase


_SOURCE = "https://example.test/article"
_TEXT = "Example model uses less memory."
_AUTHOR = "urn:li:person:Example"
_LINKEDIN_ID = "urn:li:share:456"


def _draft(network: str, text: str = _TEXT):
    return SimpleNamespace(
        network=network, text=text, status="valid", article=Article("Example news", _SOURCE)
    )


def _response(status: int, *, x_id: str | None = None, linkedin_id: str | None = None) -> Response:
    response = Response()
    response.status_code = status
    response._content = json.dumps({"data": {"id": x_id}} if x_id else {}).encode("utf-8")
    response._content_consumed = True
    if linkedin_id:
        response.headers["x-restli-id"] = linkedin_id
    return response


class AgentDeliveryTests(PublisherTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.errors = self.stack.enter_context(redirect_stderr(io.StringIO()))
        self.write_profiles(
            X_PROFILE={
                "CONSUMER_KEY": "example-key", "CONSUMER_SECRET": "example-secret",
                "ACCESS_TOKEN": "example-token", "ACCESS_TOKEN_SECRET": "example-token-secret", "ACCOUNT_ID": "789",
            },
            LINKEDIN_PROFILE={"ACCESS_TOKEN": "example-linkedin-token", "AUTHOR_URN": _AUTHOR},
        )
        self.http = self.stack.enter_context(patch("requests.sessions.Session.request"))
        self.http.side_effect = AssertionError("Unexpected HTTP request")

    def test_x_success_and_linkedin_rejection_are_reported_separately(self) -> None:
        self.http.side_effect = [_response(201, x_id="123"), _response(403)]
        batch = PublishBatch()
        batch.send(1, _draft("x"))
        batch.send(2, _draft("linkedin"))
        self.assertEqual(batch.finish(), 1)
        self.assertEqual(self.http.call_count, 2)
        self.assertIn("Draft 1 (X): Published", self.output.getvalue())
        self.assertIn("Draft 2 (LinkedIn): Rejected", self.output.getvalue())
        self.assertNotIn("example-linkedin-token", self.errors.getvalue())
        entry, = post_history.load_recent_posts()
        self.assertEqual((entry["network"], entry["account_id"], entry["post_id"]), ("x", "789", "123"))
        PublishBatch().send(1, _draft("x"))
        self.assertEqual(self.http.call_count, 2)

    def test_linkedin_confirmation_records_its_own_destination_and_exact_text(self) -> None:
        self.http.side_effect = [_response(201, x_id="123"), _response(201, linkedin_id=_LINKEDIN_ID)]
        text = _TEXT + "\n\nConsider the result (including memory)."
        batch = PublishBatch()
        batch.send(1, _draft("x"))
        batch.send(2, _draft("linkedin", text))
        self.assertEqual(batch.finish(), 0)
        response_args = self.http.call_args
        self.assertEqual(response_args.kwargs["url"], "https://api.linkedin.com/rest/posts")
        self.assertEqual(response_args.kwargs["headers"]["Authorization"], "Bearer example-linkedin-token")
        self.assertEqual(response_args.kwargs["json"]["author"], _AUTHOR)
        self.assertEqual(response_args.kwargs["json"]["commentary"], text.replace("(", r"\(").replace(")", r"\)"))
        self.assertEqual(response_args.kwargs["timeout"], (5, 30))
        entry, = post_history.load_recent_posts(network="linkedin")
        self.assertEqual((entry["account_id"], entry["post_id"], entry["post"]), (_AUTHOR, _LINKEDIN_ID, text))
        self.assertEqual(entry["source_url"], _SOURCE)
        entry, = post_history.load_recent_posts(1, network="x")
        self.assertEqual(entry["network"], "x")

    def test_expired_linkedin_authorization_is_a_definite_rejection(self) -> None:
        self.http.side_effect = [_response(401)]
        batch = PublishBatch()
        batch.send(1, _draft("linkedin"))
        self.assertEqual(batch.finish(), 1)
        self.assertIn("Renew the member access token", self.errors.getvalue())
        self.assertIsNone(post_history.load_pending_post("linkedin"))
        self.assertFalse(self.history.exists())

    def test_unknown_linkedin_outcome_blocks_retry_and_leaves_x_available(self) -> None:
        self.http.side_effect = [ReadTimeout, _response(201, x_id="123")]
        batch = PublishBatch()
        batch.send(1, _draft("linkedin"))
        batch.send(2, _draft("linkedin"))
        batch.send(3, _draft("x"))
        self.assertEqual(batch.finish(), 1)
        self.assertEqual(self.http.call_count, 2)
        self.assertIn("Draft 1 (LinkedIn): Unknown", self.output.getvalue())
        self.assertIn("Draft 2 (LinkedIn): Skipped", self.output.getvalue())

        later = PublishBatch()
        later.send(1, _draft("linkedin"))
        self.assertEqual(later.finish(), 1)
        self.assertEqual(self.http.call_count, 2)
        self.assertEqual(post_history.load_pending_post("linkedin")["account_id"], _AUTHOR)
        post_history.reconcile_post("linkedin", _LINKEDIN_ID)
        PublishBatch().send(1, _draft("linkedin"))
        self.assertEqual(self.http.call_count, 2)
        entry, = post_history.load_recent_posts(network="linkedin")
        self.assertEqual(entry["post_id"], _LINKEDIN_ID)

    def test_interrupt_during_a_linkedin_send_stops_other_networks(self) -> None:
        self.http.side_effect = [KeyboardInterrupt]
        batch = PublishBatch()
        batch.send(1, _draft("linkedin"))
        batch.send(2, _draft("x"))
        self.assertEqual(batch.finish(), 130)
        self.http.assert_called_once()
        self.assertIsNotNone(post_history.load_pending_post("linkedin"))
        self.assertFalse(self.history.exists())

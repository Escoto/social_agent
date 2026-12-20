import json
from unittest.mock import Mock, patch

from requests import Response
from requests.exceptions import ReadTimeout

import main
import post_history
from post import PublishHistoryError, post
from social_proxy import PublishRequest, PublishResult, PublishStatus, SocialProxy
from tests.support import PublisherTestCase


_TEXT = "Example model uses less memory. #AI"
_SOURCE = "https://example.test/article"
_POST_ID = "1234567890"
_X_SETTINGS = {
    "CONSUMER_KEY": "test-key",
    "CONSUMER_SECRET": "test-secret",
    "ACCESS_TOKEN": "test-token",
    "ACCESS_TOKEN_SECRET": "test-token-secret",
}


def _x_response(status: int, payload: object) -> Response:
    response = Response()
    response.status_code = status
    response._content = json.dumps(payload).encode("utf-8")
    response._content_consumed = True
    return response


class SocialPublishingTests(PublisherTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.write_profiles(X_PROFILE=_X_SETTINGS)
        self.http_request = self.stack.enter_context(patch("requests.sessions.Session.request"))
        self.http_request.side_effect = AssertionError("Unexpected HTTP request")

    def test_proxy_returns_post_id(self) -> None:
        self.http_request.side_effect = None
        self.http_request.return_value = _x_response(201, {"data": {"id": _POST_ID}})
        result = SocialProxy(settings=_X_SETTINGS).publish(PublishRequest(_TEXT))
        self.assertEqual(result, PublishResult(PublishStatus.PUBLISHED, post_id=_POST_ID))
        self.assertFalse(self.history.exists())

    def test_proxy_selects_a_registered_platform(self) -> None:
        platform = Mock()
        factory = Mock(return_value=platform)
        proxy = SocialProxy("EXAMPLE", settings={}, factories={"example": factory})
        request = PublishRequest(_TEXT)
        self.assertIs(proxy.publish(request), platform.publish.return_value)
        factory.assert_called_once_with({})
        platform.publish.assert_called_once_with(request)
        self.http_request.assert_not_called()

    def test_publisher_sends_only_text_and_records_success_once(self) -> None:
        self.http_request.side_effect = None
        self.http_request.return_value = _x_response(201, {"data": {"id": _POST_ID}})
        post(_TEXT, source_url=_SOURCE)
        post(_TEXT, source_url=_SOURCE)

        self.http_request.assert_called_once()
        method, url = self.http_request.call_args.args
        self.assertEqual(method, "POST")
        self.assertTrue(url.endswith("/2/tweets"))
        self.assertEqual(self.http_request.call_args.kwargs["json"], {"text": _TEXT})
        self.assertIsNotNone(self.http_request.call_args.kwargs["auth"])
        entry, = post_history.load_recent_posts()
        self.assertEqual(entry["post"], _TEXT)
        self.assertEqual(entry["source_url"], _SOURCE)
        self.assertEqual(entry["network"], "x")
        self.assertEqual(entry["post_id"], _POST_ID)
        self.assertIsNone(post_history.load_pending_post("x"))
        self.assertIn("Posted to X", self.output.getvalue())
        self.assertIn("already in X history", self.output.getvalue())

    def test_publisher_keeps_legacy_records_when_it_adds_a_post(self) -> None:
        old_post = {"date": "2020-01-01", "post": "Example team tests a new tool. #AI"}
        legacy = json.dumps({"posts": [old_post]})
        self.legacy_history.write_text(legacy, encoding="utf-8")
        self.http_request.side_effect = None
        self.http_request.return_value = _x_response(201, {"data": {"id": _POST_ID}})

        post(_TEXT, source_url=_SOURCE)

        first, second = post_history.load_recent_posts()
        self.assertEqual(first, old_post)
        self.assertEqual(second["post"], _TEXT)
        self.assertEqual(second["source_url"], _SOURCE)
        self.assertEqual(self.legacy_history.read_text(encoding="utf-8"), legacy)
        self.http_request.assert_called_once()

    def test_rejection_does_not_write_history(self) -> None:
        self.http_request.side_effect = None
        self.http_request.return_value = _x_response(
            402, {"detail": "Example rejected request with private provider details"}
        )
        with self.assertRaisesRegex(RuntimeError, r"HTTP 402.*credit balance") as caught:
            post(_TEXT)
        self.assertNotIn("private provider details", str(caught.exception))
        self.http_request.assert_called_once()
        self.assertFalse(self.history.exists())
        self.assertIsNone(post_history.load_pending_post("x"))

    def test_unknown_results_do_not_retry_or_write_history(self) -> None:
        outcomes = (
            ReadTimeout,
            KeyboardInterrupt,
            _x_response(408, {}),
            _x_response(503, {}),
            _x_response(201, {}),
            _x_response(201, []),
        )
        for outcome in outcomes:
            with self.subTest(outcome=outcome):
                self.http_request.reset_mock()
                self.http_request.side_effect = [outcome]
                with self.assertRaisesRegex(RuntimeError, "Check the X account"):
                    post(_TEXT)
                self.http_request.assert_called_once()
                self.assertFalse(self.history.exists())
                with self.assertRaises(post_history.PendingPostError):
                    post(_TEXT)
                self.http_request.assert_called_once()
                post_history.reconcile_post("x", "absent")
        self.assertNotIn("Posted to X", self.output.getvalue())

    def test_legacy_duplicate_stops_before_request(self) -> None:
        self.legacy_history.write_text(
            json.dumps({"posts": [{"date": "2020-01-01", "post": _TEXT}]}), encoding="utf-8"
        )
        post(_TEXT.replace("#AI", "#Models"))
        self.http_request.assert_not_called()
        self.assertFalse(self.history.exists())
        self.assertIn("already in X history", self.output.getvalue())

    def test_history_error_reports_confirmed_post_id(self) -> None:
        self.http_request.side_effect = None
        self.http_request.return_value = _x_response(201, {"data": {"id": _POST_ID}})
        with patch("post.record_published_post", side_effect=OSError) as record:
            with self.assertRaisesRegex(PublishHistoryError, _POST_ID):
                post(_TEXT, source_url=_SOURCE)
        self.http_request.assert_called_once()
        record.assert_called_once_with(_TEXT, source_url=_SOURCE, post_id=_POST_ID, network="x", account_id=None)
        self.assertNotIn("Posted to X", self.output.getvalue())
        self.assertIsNotNone(post_history.load_pending_post("x"))

        post_history.reconcile_post("x", _POST_ID)
        post(_TEXT, source_url=_SOURCE)
        entry, = post_history.load_recent_posts()
        self.assertEqual(entry["post_id"], _POST_ID)
        self.http_request.assert_called_once()

    def test_confirmed_post_is_not_sent_again_outside_recent_history(self) -> None:
        post_history.record_published_post(_TEXT, post_id=_POST_ID)
        for number in range(post_history.HISTORY_LIMIT):
            post_history.record_published_post(f"Example post {number}")
        post(_TEXT)
        self.http_request.assert_not_called()

    def test_recovery_does_not_record_an_existing_post_id_twice(self) -> None:
        post_history.reserve_post("x", _TEXT, _SOURCE)
        post_history.record_published_post(_TEXT, source_url=_SOURCE, post_id=_POST_ID)
        post_history.reconcile_post("x", _POST_ID)
        entry, = post_history.load_recent_posts()
        self.assertEqual(entry["post_id"], _POST_ID)
        self.assertIsNone(post_history.load_pending_post("x"))

    def test_recovery_and_another_send_wait_for_an_active_send(self) -> None:
        with post_history.lock_publish():
            post_history.reserve_post("x", _TEXT, _SOURCE)
            with self.assertRaises(post_history.PendingPostError):
                post_history.reconcile_post("x", "absent")
            with self.assertRaises(post_history.PendingPostError):
                post(_TEXT)
        self.assertIsNotNone(post_history.load_pending_post("x"))
        self.http_request.assert_not_called()
        post_history.reconcile_post("x", "absent")

    def test_missing_credentials_stop_before_request(self) -> None:
        self.write_profiles(X_PROFILE={**_X_SETTINGS, "CONSUMER_KEY": ""})
        with self.assertRaisesRegex(RuntimeError, r"Missing keys in \[X_PROFILE\].*CONSUMER_KEY"):
            post(_TEXT)
        self.http_request.assert_not_called()
        self.assertIsNone(post_history.load_pending_post("x"))

    def test_post_with_link_stops_before_request(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "Remove the link"):
            post(f"{_TEXT} {_SOURCE}")
        self.http_request.assert_not_called()
        self.assertFalse(self.history.exists())

    def test_cancel_stops_before_request(self) -> None:
        with (
            patch("main.sys.stdin", Mock(isatty=Mock(return_value=True))),
            patch("main.sys.stdout.isatty", return_value=True),
            patch("main.get_top_ai_story", return_value="example articles"),
            patch("main.get_tweet", return_value=(_TEXT, _SOURCE)),
            patch("main._approve_draft", return_value=False),
        ):
            main.main()
        self.http_request.assert_not_called()
        self.assertFalse(self.history.exists())
        self.assertIn("Canceled", self.output.getvalue())

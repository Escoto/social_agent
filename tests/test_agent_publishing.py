import io
from contextlib import redirect_stderr
from unittest.mock import patch

from social_agents.publishing import _send_approved_draft
from social_proxy import PublishResult, PublishStatus
from tests.support import PublisherTestCase


class AgentDeliveryTests(PublisherTestCase):
    def test_delivery_reports_each_provider_outcome(self) -> None:
        text = "Example model uses less memory. #AI"
        source = "https://example.test/article"
        cases = (
            (PublishResult(PublishStatus.PUBLISHED, post_id="123"), (False, False), "Posted to X"),
            (PublishResult(PublishStatus.REJECTED, message="X rejected the post."), (True, False), "rejected"),
            (PublishResult(PublishStatus.UNKNOWN, message="Check X."), (True, True), "outcome is unknown"),
            (None, (False, False), "already in X history"),
        )
        for result, expected, message in cases:
            with (
                self.subTest(result=result),
                patch("social_agents.publishing.publish_approved_x_post", return_value=result) as publish,
                redirect_stderr(io.StringIO()) as errors,
            ):
                self.output.seek(0)
                self.output.truncate(0)
                self.assertEqual(_send_approved_draft(text, source), expected)
                publish.assert_called_once_with(text, source_url=source)
                self.assertIn(message, self.output.getvalue() + errors.getvalue())

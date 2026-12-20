import traceback

from provider_profiles import load_profile
from tests.support import PublisherTestCase


class ProviderProfileTests(PublisherTestCase):
    def test_reads_only_requested_fields_and_preserves_literal_tokens(self) -> None:
        self.write_profiles(
            NEWSAPI={"TOKEN": "example-%(literal)s", "OTHER": "unused"},
            X_PROFILE={"ACCESS_TOKEN": "example-x-token"},
        )

        self.assertEqual(load_profile("NEWSAPI", "TOKEN"), {"TOKEN": "example-%(literal)s"})

    def test_missing_section_identifies_the_section_and_file(self) -> None:
        self.write_profiles(NEWSAPI={"TOKEN": "example-news-token"})

        with self.assertRaisesRegex(RuntimeError, r"Add a \[LINKEDIN_PROFILE\] section to ~/social_agent/\.social_agent"):
            load_profile("LINKEDIN_PROFILE", "ACCESS_TOKEN", "AUTHOR_URN")

    def test_invalid_ini_error_omits_file_contents(self) -> None:
        self.profile_file.write_text("[NEWSAPI]\nexample-secret-on-an-invalid-line\n", encoding="utf-8")

        with self.assertRaisesRegex(RuntimeError, "Use valid INI format") as error:
            load_profile("NEWSAPI", "TOKEN")

        self.assertNotIn("example-secret-on-an-invalid-line", "".join(traceback.format_exception(error.exception)))

import json

import post_history
from tests.support import PublisherTestCase


_OLD = {"date": "2020-01-01", "post": "Example historical X post."}


class HistoryMigrationTests(PublisherTestCase):
    def test_preview_backfill_and_backup_preserve_records(self) -> None:
        known = {**_OLD, "network": "x", "post_id": "123", "source_url": "https://example.test/article"}
        original = (json.dumps(_OLD) + "\n" + json.dumps(known)).encode("utf-8")
        self.history.write_bytes(original)

        preview = post_history.migrate_history()
        self.assertEqual((preview.records, preview.updates), (2, 2))
        self.assertIsNone(preview.backup)
        self.assertEqual(self.history.read_bytes(), original)
        self.assertFalse((self.history.parent / ".history-backups").exists())

        applied = post_history.migrate_history(apply=True)
        self.assertEqual(applied.backup.read_bytes(), original)
        older, newer = post_history.load_recent_posts()
        self.assertEqual(older["network"], "x")
        self.assertEqual(older["schema_version"], post_history.SCHEMA_VERSION)
        self.assertIsNone(older["post_id"])
        self.assertIsNone(older["account_id"])
        self.assertEqual(newer["post_id"], "123")
        self.assertEqual(newer["source_url"], known["source_url"])
        self.assertEqual(older["date"], _OLD["date"])
        self.assertEqual(older["post"], _OLD["post"])

        repeat = post_history.migrate_history(apply=True)
        self.assertEqual(repeat.updates, 0)
        self.assertIsNone(repeat.backup)

    def test_legacy_only_migration_keeps_original(self) -> None:
        original = json.dumps({"posts": [_OLD]}).encode("utf-8")
        self.legacy_history.write_bytes(original)
        applied = post_history.migrate_history(apply=True)
        self.assertEqual(applied.backup.read_bytes(), original)
        self.assertEqual(self.legacy_history.read_bytes(), original)
        record, = post_history.load_recent_posts()
        self.assertEqual(record["network"], "x")

    def test_invalid_archive_is_left_intact(self) -> None:
        invalid = b'{"post":'
        self.history.write_bytes(invalid)
        with self.assertRaisesRegex(RuntimeError, "Could not migrate"):
            post_history.migrate_history(apply=True)
        self.assertEqual(self.history.read_bytes(), invalid)

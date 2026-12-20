import io
import os
import unittest
from configparser import ConfigParser
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import post_history
from post_creation import candidates, drafting


class PublisherTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        directory = Path(self.stack.enter_context(TemporaryDirectory()))
        self.history = directory / "log.jsonl"
        self.legacy_history = directory / "log.json"
        self.custom_voice = directory / "custom_voice.md"
        self.profile_file = directory / "social_agent" / ".social_agent"
        self.profile_file.parent.mkdir()
        self.stack.enter_context(patch.object(Path, "home", return_value=directory))
        self.stack.enter_context(patch.multiple(
            post_history, LOG_PATH=self.history, LEGACY_LOG_PATH=self.legacy_history
        ))
        self.stack.enter_context(patch.dict(os.environ, {}, clear=True))
        self.stack.enter_context(patch.object(candidates, "ENV_FILE", directory / ".env"))
        self.stack.enter_context(patch.object(drafting, "ENV_FILE", directory / ".env"))
        self.stack.enter_context(patch.object(drafting, "CUSTOM_VOICE_FILE", self.custom_voice))
        self.output = self.stack.enter_context(redirect_stdout(io.StringIO()))

        for target in (
            "socket.getaddrinfo",
            "socket.socket.connect",
            "socket.socket.connect_ex",
            "requests.sessions.Session.request",
            "subprocess.Popen",
            "builtins.input",
        ):
            guard = self.stack.enter_context(patch(
                target, side_effect=AssertionError(f"Unexpected call to {target}")
            ))
            self.addCleanup(guard.assert_not_called)

    def write_profiles(self, **sections: dict[str, str]) -> None:
        parser = ConfigParser(interpolation=None)
        parser.optionxform = str
        parser.read_dict(sections)
        with self.profile_file.open("w", encoding="utf-8-sig") as file:
            parser.write(file)

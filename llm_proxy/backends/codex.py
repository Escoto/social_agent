import json
import os
import shutil
import subprocess
from collections.abc import Mapping
from pathlib import Path
from tempfile import TemporaryDirectory

from ..contracts import GenerationError


DEFAULT_MODEL = "gpt-6.2-sol"


def _find_codex(environment: Mapping[str, str]) -> str:
    codex = shutil.which("codex", path=environment.get("PATH"))
    if codex:
        return codex

    if os.name == "nt":
        # The Windows desktop app bundles the CLI without adding it to PATH.
        powershell = (
            Path(environment.get("SYSTEMROOT") or environment.get("SystemRoot") or r"C:\Windows")
            / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        )
        try:
            packages = subprocess.run(
                [
                    str(powershell), "-NoProfile", "-NonInteractive", "-Command",
                    "Get-AppxPackage -Name OpenAI.Codex | Sort-Object Version -Descending "
                    "| Select-Object -ExpandProperty InstallLocation",
                ],
                env=environment,
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            packages = None

        if packages and packages.returncode == 0:
            for location in packages.stdout.splitlines():
                if location.strip():
                    app_cli = Path(location.strip()) / "app" / "resources" / "codex.exe"
                    if app_cli.is_file():
                        return str(app_cli)

    raise GenerationError("Codex CLI was not found. Install the CLI or the Codex desktop app.")


class CodexBackend:
    def __init__(self, model: str | None, environment: Mapping[str, str]) -> None:
        self._model = model or DEFAULT_MODEL
        self._environment = {
            key: value
            for key, value in environment.items()
            if not key.upper().endswith("_API_KEY") or key.upper() == "CODEX_API_KEY"
        }
        self._executable: str | None = None

    def generate_json(self, *, instructions: str, schema: dict, context: dict) -> dict:
        if self._executable is None:
            self._executable = _find_codex(self._environment)

        with TemporaryDirectory(prefix="llm-codex-") as directory:
            schema_path = Path(directory) / "output_schema.json"
            schema_path.write_text(json.dumps(schema), encoding="utf-8")
            try:
                result = subprocess.run(
                    [
                        self._executable, "exec", "--ephemeral", "--ignore-user-config",
                        "--skip-git-repo-check", "--sandbox", "read-only",
                        "--disable", "shell_tool", "--disable", "view_image",
                        "--disable", "multi_agent", "--disable", "multi_agent_v2",
                        "-c", 'web_search="disabled"', "-c", 'approval_policy="never"',
                        "--model", self._model, "--output-schema", str(schema_path), instructions,
                    ],
                    cwd=directory,
                    env=self._environment,
                    input=json.dumps(context, ensure_ascii=False),
                    capture_output=True,
                    encoding="utf-8",
                    timeout=120,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                raise GenerationError("Codex CLI timed out while generating a response.") from exc
            except OSError as exc:
                raise GenerationError("Could not start Codex CLI.") from exc

        if result.returncode != 0:
            raise GenerationError(
                f"Codex CLI exited with code {result.returncode}. Check `codex login status`."
            )

        try:
            response = json.loads(result.stdout)
        except ValueError as exc:
            raise GenerationError("Codex CLI returned invalid JSON.") from exc
        if not isinstance(response, dict):
            raise GenerationError("Codex CLI did not return a JSON object.")
        return response

import os
from collections.abc import Callable, Mapping

from .backends.codex import CodexBackend
from .contracts import GenerationError, LLMBackend


BackendFactory = Callable[[str | None, Mapping[str, str]], LLMBackend]


class LLMProxy:
    """Select one backend for the lifetime of a drafting run."""

    def __init__(
        self,
        backend: str | None = None,
        *,
        model: str | None = None,
        environment: Mapping[str, str] | None = None,
        factories: Mapping[str, BackendFactory] | None = None,
    ) -> None:
        available: dict[str, BackendFactory] = {"codex": CodexBackend}
        if factories:
            available.update(factories)
        name = (backend or "codex").strip().lower()
        if name not in available:
            choices = ", ".join(sorted(available))
            raise GenerationError(f"Unknown LLM backend {name!r}. Available backends: {choices}.")
        self._backend = available[name](model, os.environ if environment is None else environment)

    def generate_json(self, *, instructions: str, schema: dict, context: dict) -> dict:
        return self._backend.generate_json(instructions=instructions, schema=schema, context=context)

from typing import Protocol


class GenerationError(RuntimeError):
    """The configured backend could not return a structured response."""


class LLMBackend(Protocol):
    def generate_json(self, *, instructions: str, schema: dict, context: dict) -> dict:
        """Return a JSON object for the supplied schema without acting on context."""
        ...

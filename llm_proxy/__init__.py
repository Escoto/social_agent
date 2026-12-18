"""Provider-independent structured generation."""

from .contracts import GenerationError, LLMBackend
from .proxy import LLMProxy

__all__ = ["GenerationError", "LLMBackend", "LLMProxy"]

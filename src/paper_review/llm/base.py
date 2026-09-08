"""Small provider boundary used by real Responses API and offline fakes."""

from dataclasses import dataclass
from typing import Protocol

from paper_review.models import TokenUsage


class LLMError(RuntimeError):
    """Raised for transport, refusal, incomplete, or malformed provider output."""


@dataclass(frozen=True)
class StructuredRequest:
    """One stateless structured-output request with no provider-specific objects."""

    schema_name: str
    instructions: str
    input_text: str
    schema: dict[str, object]


@dataclass(frozen=True)
class StructuredResponse:
    """Parsed provider output and usage at the testable application boundary."""

    payload: dict[str, object]
    usage: TokenUsage
    response_id: str


class LLMProvider(Protocol):
    """Generate one structured response without retaining server-side state."""

    name: str
    model: str
    reasoning_effort: str
    cache_identity: str
    supports_repair: bool

    def generate(self, request: StructuredRequest) -> StructuredResponse:
        """Return completed structured JSON or raise ``LLMError``."""
        ...

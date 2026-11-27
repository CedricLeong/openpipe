"""Base interfaces for OpenPipe's model-agnostic provider layer."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path


@dataclass
class LLMResponse:
    text: str
    provider: str
    model: str
    used_fallback: bool = False


class LLMProvider(ABC):
    provider_id: str
    default_model: str

    @abstractmethod
    async def complete(
        self,
        system_prompt: str,
        user_prompt: str,
        model: str | None = None,
        workspace_dir: Path | None = None,
    ) -> LLMResponse:
        """Generate a completion from the provider."""

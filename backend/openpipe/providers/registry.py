"""Registry of BYOK API providers, local Ollama, coding CLI adapters, and builtin fallback."""

from __future__ import annotations

import asyncio
import os
import shutil
from pathlib import Path
from typing import Any

import httpx

from openpipe.models import ProviderInfo
from openpipe.providers.base import LLMProvider, LLMResponse


class OpenAIProvider(LLMProvider):
    provider_id = "openai"
    default_model = "gpt-4o-mini"

    def __init__(self, api_key: str) -> None:
        self.api_key = api_key

    async def complete(
        self,
        system_prompt: str,
        user_prompt: str,
        model: str | None = None,
        workspace_dir: Path | None = None,
    ) -> LLMResponse:
        chosen = model or self.default_model
        async with httpx.AsyncClient(timeout=90.0) as client:
            resp = await client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={
                    "model": chosen,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    "temperature": 0.2,
                },
            )
            resp.raise_for_status()
            data = resp.json()
            text = data["choices"][0]["message"]["content"]
            return LLMResponse(text=text, provider=self.provider_id, model=chosen)


class AnthropicProvider(LLMProvider):
    provider_id = "anthropic"
    default_model = "claude-3-7-sonnet-latest"

    def __init__(self, api_key: str) -> None:
        self.api_key = api_key

    async def complete(
        self,
        system_prompt: str,
        user_prompt: str,
        model: str | None = None,
        workspace_dir: Path | None = None,
    ) -> LLMResponse:
        chosen = model or self.default_model
        async with httpx.AsyncClient(timeout=90.0) as client:
            resp = await client.post(
                "https://api.anthropic.com/v1/messages",
                headers={
                    "x-api-key": self.api_key,
                    "anthropic-version": "2023-06-01",
                },
                json={
                    "model": chosen,
                    "max_tokens": 4096,
                    "system": system_prompt,
                    "messages": [{"role": "user", "content": user_prompt}],
                },
            )
            resp.raise_for_status()
            data = resp.json()
            parts = [block.get("text", "") for block in data.get("content", []) if block.get("type") == "text"]
            return LLMResponse(text="\n".join(parts), provider=self.provider_id, model=chosen)


class GeminiProvider(LLMProvider):
    provider_id = "gemini"
    default_model = "gemini-2.5-flash"

    def __init__(self, api_key: str) -> None:
        self.api_key = api_key

    async def complete(
        self,
        system_prompt: str,
        user_prompt: str,
        model: str | None = None,
        workspace_dir: Path | None = None,
    ) -> LLMResponse:
        chosen = model or self.default_model
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{chosen}:generateContent?key={self.api_key}"
        async with httpx.AsyncClient(timeout=90.0) as client:
            resp = await client.post(
                url,
                json={
                    "system_instruction": {"parts": [{"text": system_prompt}]},
                    "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                },
            )
            resp.raise_for_status()
            data = resp.json()
            parts = data["candidates"][0]["content"]["parts"]
            text = "\n".join(p.get("text", "") for p in parts)
            return LLMResponse(text=text, provider=self.provider_id, model=chosen)


class OllamaProvider(LLMProvider):
    provider_id = "ollama"
    default_model = "qwen2.5-coder:7b"

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")

    async def complete(
        self,
        system_prompt: str,
        user_prompt: str,
        model: str | None = None,
        workspace_dir: Path | None = None,
    ) -> LLMResponse:
        chosen = model or self.default_model
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(
                f"{self.base_url}/api/chat",
                json={
                    "model": chosen,
                    "stream": False,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                },
            )
            resp.raise_for_status()
            data = resp.json()
            text = data.get("message", {}).get("content", "")
            return LLMResponse(text=text, provider=self.provider_id, model=chosen)


class CodingCLIProvider(LLMProvider):
    """Adapter for local coding agent CLIs (Claude Code, Codex CLI)."""

    def __init__(self, provider_id: str, binary: str, args: list[str], default_model: str) -> None:
        self.provider_id = provider_id
        self.binary = binary
        self.args = args
        self.default_model = default_model

    async def complete(
        self,
        system_prompt: str,
        user_prompt: str,
        model: str | None = None,
        workspace_dir: Path | None = None,
    ) -> LLMResponse:
        combined = f"{system_prompt}\n\n---\n\n{user_prompt}"
        cmd = [self.binary, *self.args, combined]
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=str(workspace_dir) if workspace_dir else None,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=180.0)
        if proc.returncode != 0:
            raise RuntimeError(f"{self.binary} exited with {proc.returncode}: {stderr.decode(errors='replace')}")
        return LLMResponse(
            text=stdout.decode(errors="replace").strip(),
            provider=self.provider_id,
            model=model or self.default_model,
        )


class BuiltinLocalProvider(LLMProvider):
    """Zero-config local fallback so OpenPipe works out-of-the-box without API keys."""

    provider_id = "builtin"
    default_model = "openpipe-local-rules-v1"

    async def complete(
        self,
        system_prompt: str,
        user_prompt: str,
        model: str | None = None,
        workspace_dir: Path | None = None,
    ) -> LLMResponse:
        return LLMResponse(
            text="[builtin-fallback]",
            provider=self.provider_id,
            model=self.default_model,
            used_fallback=True,
        )


class ProviderRegistry:
    """Resolves configured BYOK providers, local Ollama, and coding CLI adapters."""

    def __init__(self, settings: dict[str, Any]) -> None:
        self.settings = settings

    def _key(self, setting_key: str, env_key: str) -> str:
        return (self.settings.get(setting_key) or os.environ.get(env_key) or "").strip()

    def list_providers(self) -> list[ProviderInfo]:
        openai_ok = bool(self._key("openai_api_key", "OPENAI_API_KEY"))
        anthropic_ok = bool(self._key("anthropic_api_key", "ANTHROPIC_API_KEY"))
        gemini_ok = bool(self._key("gemini_api_key", "GEMINI_API_KEY"))
        claude_cli_ok = shutil.which("claude") is not None
        codex_cli_ok = shutil.which("codex") is not None
        ollama_url = self.settings.get("ollama_base_url", "http://localhost:11434")

        return [
            ProviderInfo(
                id="auto",
                label="Auto (Best Available)",
                kind="builtin",
                available=True,
                default_model="",
                note="Uses first configured API key, then CLI adapter, else built-in local generator.",
            ),
            ProviderInfo(
                id="anthropic",
                label="Anthropic Claude",
                kind="api",
                available=anthropic_ok,
                default_model=AnthropicProvider.default_model,
                note="Set ANTHROPIC_API_KEY or configure in Settings",
            ),
            ProviderInfo(
                id="openai",
                label="OpenAI",
                kind="api",
                available=openai_ok,
                default_model=OpenAIProvider.default_model,
                note="Set OPENAI_API_KEY or configure in Settings",
            ),
            ProviderInfo(
                id="gemini",
                label="Google Gemini",
                kind="api",
                available=gemini_ok,
                default_model=GeminiProvider.default_model,
                note="Set GEMINI_API_KEY or configure in Settings",
            ),
            ProviderInfo(
                id="ollama",
                label="Ollama (Local)",
                kind="local",
                available=True,
                default_model=OllamaProvider.default_model,
                note=f"Local runtime at {ollama_url}",
            ),
            ProviderInfo(
                id="cli_claude",
                label="Claude Code CLI",
                kind="cli",
                available=claude_cli_ok,
                default_model="claude-code",
                note="Invokes local `claude -p` in the pipeline workspace",
            ),
            ProviderInfo(
                id="cli_codex",
                label="Codex CLI",
                kind="cli",
                available=codex_cli_ok,
                default_model="codex-cli",
                note="Invokes local `codex exec` in the pipeline workspace",
            ),
            ProviderInfo(
                id="builtin",
                label="Built-in Local Engine",
                kind="builtin",
                available=True,
                default_model=BuiltinLocalProvider.default_model,
                note="Deterministic zero-key pipeline generator & self-healer for offline testing",
            ),
        ]

    def resolve(self, provider_id: str | None = None) -> LLMProvider:
        target = (provider_id or self.settings.get("default_provider") or "auto").strip()
        openai_key = self._key("openai_api_key", "OPENAI_API_KEY")
        anthropic_key = self._key("anthropic_api_key", "ANTHROPIC_API_KEY")
        gemini_key = self._key("gemini_api_key", "GEMINI_API_KEY")
        ollama_url = self.settings.get("ollama_base_url", "http://localhost:11434")

        if target == "openai" and openai_key:
            return OpenAIProvider(openai_key)
        if target == "anthropic" and anthropic_key:
            return AnthropicProvider(anthropic_key)
        if target == "gemini" and gemini_key:
            return GeminiProvider(gemini_key)
        if target == "ollama":
            return OllamaProvider(ollama_url)
        if target == "cli_claude" and shutil.which("claude"):
            return CodingCLIProvider("cli_claude", "claude", ["-p"], "claude-code")
        if target == "cli_codex" and shutil.which("codex"):
            return CodingCLIProvider("cli_codex", "codex", ["exec"], "codex-cli")
        if target == "builtin":
            return BuiltinLocalProvider()

        # Auto resolution order: API keys -> Builtin fallback (fast, non-blocking)
        if anthropic_key:
            return AnthropicProvider(anthropic_key)
        if openai_key:
            return OpenAIProvider(openai_key)
        if gemini_key:
            return GeminiProvider(gemini_key)
        return BuiltinLocalProvider()

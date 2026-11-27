"""Configuration and local-first workspace layout for OpenPipe."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


def get_openpipe_home() -> Path:
    """Return the root OpenPipe workspace directory (defaults to ~/OpenPipe)."""
    env_home = os.environ.get("OPENPIPE_HOME")
    if env_home:
        return Path(env_home).expanduser().resolve()
    return (Path.home() / "OpenPipe").resolve()


class WorkspacePaths:
    """Structured local-first directory layout mirroring OpenBot's workspace model."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = (root or get_openpipe_home()).resolve()
        self.pipelines_dir = self.root / "Pipelines"
        self.shared_dir = self.root / "Shared"
        self.transfers_dir = self.shared_dir / "Transfers"
        self.state_db = self.root / "state.db"
        self.audit_log = self.root / "audit.jsonl"
        self.settings_file = self.root / "settings.json"

    def ensure(self) -> "WorkspacePaths":
        self.root.mkdir(parents=True, exist_ok=True)
        self.pipelines_dir.mkdir(parents=True, exist_ok=True)
        self.shared_dir.mkdir(parents=True, exist_ok=True)
        self.transfers_dir.mkdir(parents=True, exist_ok=True)
        if not self.audit_log.exists():
            self.audit_log.touch()
        if not self.settings_file.exists():
            self.save_settings(default_settings())
        return self

    def pipeline_dir(self, pipeline_id: str) -> Path:
        return self.pipelines_dir / pipeline_id

    def load_settings(self) -> dict[str, Any]:
        if not self.settings_file.exists():
            return default_settings()
        try:
            data = json.loads(self.settings_file.read_text(encoding="utf-8"))
            merged = default_settings()
            merged.update(data)
            return merged
        except Exception:
            return default_settings()

    def save_settings(self, settings: dict[str, Any]) -> None:
        self.settings_file.parent.mkdir(parents=True, exist_ok=True)
        self.settings_file.write_text(json.dumps(settings, indent=2), encoding="utf-8")


def default_settings() -> dict[str, Any]:
    return {
        "default_provider": "auto",
        "default_model": "",
        "ollama_base_url": os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434"),
        "openai_api_key": "",
        "anthropic_api_key": "",
        "gemini_api_key": "",
        "auto_heal_requires_approval": False,
        "scheduler_enabled": True,
    }

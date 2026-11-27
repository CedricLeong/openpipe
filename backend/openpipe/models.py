"""Pydantic domain models for OpenPipe."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal
from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


PipelineStatus = Literal["idle", "running", "healthy", "degraded", "failed", "healing"]
AutoHealMode = Literal["auto", "require_approval", "disabled"]


class PipelineSpec(BaseModel):
    id: str
    name: str
    description: str
    owner_agent: str = "Pipeline Maintainer"
    provider: str = "auto"
    model: str = ""
    schedule_minutes: int = 0  # 0 = manual only
    auto_heal: AutoHealMode = "auto"
    source_type: str = "python_dlt"
    destination: str = "duckdb"
    status: PipelineStatus = "idle"
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)
    last_run_at: str | None = None
    last_error: str | None = None
    row_count: int = 0
    tables: list[str] = Field(default_factory=list)


class CreatePipelineRequest(BaseModel):
    prompt: str = Field(..., min_length=3, description="Natural language description of the data pipeline")
    name: str | None = None
    provider: str = "auto"
    model: str = ""
    schedule_minutes: int = 0
    auto_heal: AutoHealMode = "auto"


class UpdatePipelineRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    provider: str | None = None
    model: str | None = None
    schedule_minutes: int | None = None
    auto_heal: AutoHealMode | None = None


class RunRecord(BaseModel):
    id: str
    pipeline_id: str
    trigger: Literal["manual", "scheduled", "heal_verify", "chat"] = "manual"
    status: Literal["running", "success", "failed"] = "running"
    started_at: str = Field(default_factory=utc_now_iso)
    finished_at: str | None = None
    duration_ms: int = 0
    rows_loaded: int = 0
    tables_snapshot: dict[str, list[dict[str, str]]] = Field(default_factory=dict)
    stdout: str = ""
    stderr: str = ""
    error_summary: str | None = None


class ChatMessage(BaseModel):
    id: str
    pipeline_id: str
    role: Literal["user", "assistant", "system"]
    content: str
    created_at: str = Field(default_factory=utc_now_iso)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1)


class FileUpdateRequest(BaseModel):
    content: str


class SqlQueryRequest(BaseModel):
    sql: str = Field(..., min_length=1)


class TransferManifest(BaseModel):
    id: str
    filename: str
    producer_pipeline: str
    consumer_pipelines: list[str] = Field(default_factory=list)
    table_name: str
    row_count: int
    size_bytes: int
    sha256: str
    schema_columns: list[dict[str, str]] = Field(default_factory=list)
    created_at: str = Field(default_factory=utc_now_iso)
    verified: bool = True


class CreateTransferRequest(BaseModel):
    producer_pipeline: str
    table_name: str
    consumer_pipelines: list[str] = Field(default_factory=list)
    format: Literal["parquet", "csv"] = "parquet"


class ApprovalRequest(BaseModel):
    id: str
    pipeline_id: str
    action_type: str
    summary: str
    diff_preview: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)
    status: Literal["pending", "approved", "rejected"] = "pending"
    created_at: str = Field(default_factory=utc_now_iso)
    resolved_at: str | None = None


class AuditEvent(BaseModel):
    timestamp: str = Field(default_factory=utc_now_iso)
    actor: str
    pipeline_id: str | None = None
    action: str
    outcome: Literal["allowed", "denied", "pending_approval", "error", "success"] = "success"
    details: dict[str, Any] = Field(default_factory=dict)


class ProviderInfo(BaseModel):
    id: str
    label: str
    kind: Literal["api", "local", "cli", "builtin"]
    available: bool
    default_model: str
    note: str = ""

"""Local-first storage layer: SQLite metadata, pipeline workspaces, SHA-256 transfers, and audit log."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

import yaml

from openpipe.config import WorkspacePaths
from openpipe.models import (
    ApprovalRequest,
    AuditEvent,
    ChatMessage,
    PipelineSpec,
    RunRecord,
    TransferManifest,
    utc_now_iso,
)


ALLOWED_PIPELINE_FILES = {
    "pipeline.yaml",
    "extract_load.py",
    "transform.sql",
    "memory.md",
}


class OpenPipeStore:
    """Manages local SQLite state + filesystem artifacts under ~/OpenPipe."""

    def __init__(self, paths: WorkspacePaths | None = None) -> None:
        self.paths = (paths or WorkspacePaths()).ensure()
        self._init_db()

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.paths.state_db))
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._conn() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS pipelines (
                    id TEXT PRIMARY KEY,
                    data TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY,
                    pipeline_id TEXT NOT NULL,
                    data TEXT NOT NULL,
                    started_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_runs_pipeline ON runs(pipeline_id, started_at DESC);

                CREATE TABLE IF NOT EXISTS messages (
                    id TEXT PRIMARY KEY,
                    pipeline_id TEXT NOT NULL,
                    data TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_messages_pipeline ON messages(pipeline_id, created_at ASC);

                CREATE TABLE IF NOT EXISTS approvals (
                    id TEXT PRIMARY KEY,
                    pipeline_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    data TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_approvals_status ON approvals(status, created_at DESC);
                """
            )

    # ---- Audit Log (append-only JSONL) ----

    def record_audit(
        self,
        actor: str,
        action: str,
        outcome: str = "success",
        pipeline_id: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> AuditEvent:
        event = AuditEvent(
            actor=actor,
            pipeline_id=pipeline_id,
            action=action,
            outcome=outcome,  # type: ignore[arg-type]
            details=details or {},
        )
        with self.paths.audit_log.open("a", encoding="utf-8") as f:
            f.write(event.model_dump_json() + "\n")
        return event

    def list_audit(self, limit: int = 100) -> list[AuditEvent]:
        if not self.paths.audit_log.exists():
            return []
        lines = self.paths.audit_log.read_text(encoding="utf-8").splitlines()
        events: list[AuditEvent] = []
        for line in reversed(lines[-limit:]):
            line = line.strip()
            if not line:
                continue
            try:
                events.append(AuditEvent.model_validate_json(line))
            except Exception:
                continue
        return events

    # ---- Pipelines ----

    def save_pipeline(self, spec: PipelineSpec) -> PipelineSpec:
        spec.updated_at = utc_now_iso()
        pdir = self.paths.pipeline_dir(spec.id)
        pdir.mkdir(parents=True, exist_ok=True)
        (pdir / "runs").mkdir(exist_ok=True)
        (pdir / "pipeline.yaml").write_text(
            yaml.safe_dump(spec.model_dump(), sort_keys=False),
            encoding="utf-8",
        )
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO pipelines (id, data, created_at, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET data=excluded.data, updated_at=excluded.updated_at
                """,
                (spec.id, spec.model_dump_json(), spec.created_at, spec.updated_at),
            )
        return spec

    def get_pipeline(self, pipeline_id: str) -> PipelineSpec | None:
        with self._conn() as conn:
            row = conn.execute("SELECT data FROM pipelines WHERE id = ?", (pipeline_id,)).fetchone()
        if not row:
            return None
        return PipelineSpec.model_validate_json(row["data"])

    def list_pipelines(self) -> list[PipelineSpec]:
        with self._conn() as conn:
            rows = conn.execute("SELECT data FROM pipelines ORDER BY updated_at DESC").fetchall()
        return [PipelineSpec.model_validate_json(r["data"]) for r in rows]

    def delete_pipeline(self, pipeline_id: str) -> bool:
        import shutil

        with self._conn() as conn:
            cur = conn.execute("DELETE FROM pipelines WHERE id = ?", (pipeline_id,))
            conn.execute("DELETE FROM runs WHERE pipeline_id = ?", (pipeline_id,))
            conn.execute("DELETE FROM messages WHERE pipeline_id = ?", (pipeline_id,))
            conn.execute("DELETE FROM approvals WHERE pipeline_id = ?", (pipeline_id,))
        pdir = self.paths.pipeline_dir(pipeline_id)
        if pdir.exists():
            shutil.rmtree(pdir, ignore_errors=True)
        return cur.rowcount > 0

    # ---- Pipeline Workspace Files ----

    def read_pipeline_files(self, pipeline_id: str) -> dict[str, str]:
        pdir = self.paths.pipeline_dir(pipeline_id)
        result: dict[str, str] = {}
        for fname in sorted(ALLOWED_PIPELINE_FILES):
            fpath = pdir / fname
            if fpath.exists():
                result[fname] = fpath.read_text(encoding="utf-8")
        return result

    def write_pipeline_file(self, pipeline_id: str, filename: str, content: str) -> Path:
        if filename not in ALLOWED_PIPELINE_FILES:
            raise ValueError(f"Unsupported pipeline file: {filename}")
        pdir = self.paths.pipeline_dir(pipeline_id)
        pdir.mkdir(parents=True, exist_ok=True)
        fpath = pdir / filename
        fpath.write_text(content, encoding="utf-8")
        return fpath

    def append_memory(self, pipeline_id: str, heading: str, body: str) -> None:
        pdir = self.paths.pipeline_dir(pipeline_id)
        mem_file = pdir / "memory.md"
        existing = mem_file.read_text(encoding="utf-8") if mem_file.exists() else f"# Memory for {pipeline_id}\n"
        entry = f"\n## {heading} ({utc_now_iso()[:19]}Z)\n{body.strip()}\n"
        mem_file.write_text(existing + entry, encoding="utf-8")

    # ---- Runs ----

    def save_run(self, run: RunRecord) -> RunRecord:
        pdir = self.paths.pipeline_dir(run.pipeline_id)
        runs_dir = pdir / "runs"
        runs_dir.mkdir(parents=True, exist_ok=True)
        (runs_dir / f"{run.id}.json").write_text(run.model_dump_json(indent=2), encoding="utf-8")
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO runs (id, pipeline_id, data, started_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET data=excluded.data
                """,
                (run.id, run.pipeline_id, run.model_dump_json(), run.started_at),
            )
        return run

    def list_runs(self, pipeline_id: str, limit: int = 25) -> list[RunRecord]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT data FROM runs WHERE pipeline_id = ? ORDER BY started_at DESC LIMIT ?",
                (pipeline_id, limit),
            ).fetchall()
        return [RunRecord.model_validate_json(r["data"]) for r in rows]

    def get_latest_run(self, pipeline_id: str) -> RunRecord | None:
        runs = self.list_runs(pipeline_id, limit=1)
        return runs[0] if runs else None

    # ---- Chat Messages ----

    def add_message(
        self,
        pipeline_id: str,
        role: str,
        content: str,
        metadata: dict[str, Any] | None = None,
    ) -> ChatMessage:
        msg = ChatMessage(
            id=f"msg_{uuid.uuid4().hex[:10]}",
            pipeline_id=pipeline_id,
            role=role,  # type: ignore[arg-type]
            content=content,
            metadata=metadata or {},
        )
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO messages (id, pipeline_id, data, created_at) VALUES (?, ?, ?, ?)",
                (msg.id, msg.pipeline_id, msg.model_dump_json(), msg.created_at),
            )
        return msg

    def list_messages(self, pipeline_id: str, limit: int = 100) -> list[ChatMessage]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT data FROM messages WHERE pipeline_id = ? ORDER BY created_at ASC LIMIT ?",
                (pipeline_id, limit),
            ).fetchall()
        return [ChatMessage.model_validate_json(r["data"]) for r in rows]

    # ---- Approvals ----

    def save_approval(self, approval: ApprovalRequest) -> ApprovalRequest:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO approvals (id, pipeline_id, status, data, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET status=excluded.status, data=excluded.data
                """,
                (approval.id, approval.pipeline_id, approval.status, approval.model_dump_json(), approval.created_at),
            )
        return approval

    def get_approval(self, approval_id: str) -> ApprovalRequest | None:
        with self._conn() as conn:
            row = conn.execute("SELECT data FROM approvals WHERE id = ?", (approval_id,)).fetchone()
        return ApprovalRequest.model_validate_json(row["data"]) if row else None

    def list_approvals(self, status: str | None = None) -> list[ApprovalRequest]:
        with self._conn() as conn:
            if status:
                rows = conn.execute(
                    "SELECT data FROM approvals WHERE status = ? ORDER BY created_at DESC",
                    (status,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT data FROM approvals ORDER BY created_at DESC").fetchall()
        return [ApprovalRequest.model_validate_json(r["data"]) for r in rows]

    # ---- Auditable Shared Transfers (SHA-256 verified, mirroring OpenBot) ----

    @staticmethod
    def sha256_file(path: Path) -> str:
        h = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()

    def register_transfer(
        self,
        artifact_path: Path,
        producer_pipeline: str,
        table_name: str,
        row_count: int,
        schema_columns: list[dict[str, str]],
        consumer_pipelines: list[str] | None = None,
    ) -> TransferManifest:
        transfer_id = f"tr_{uuid.uuid4().hex[:10]}"
        digest = self.sha256_file(artifact_path)
        manifest = TransferManifest(
            id=transfer_id,
            filename=artifact_path.name,
            producer_pipeline=producer_pipeline,
            consumer_pipelines=consumer_pipelines or [],
            table_name=table_name,
            row_count=row_count,
            size_bytes=artifact_path.stat().st_size,
            sha256=digest,
            schema_columns=schema_columns,
            verified=True,
        )
        manifest_path = artifact_path.with_suffix(artifact_path.suffix + ".openpipe-transfer.json")
        manifest_path.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
        self.record_audit(
            actor=f"pipeline:{producer_pipeline}",
            action="transfer.publish",
            outcome="success",
            pipeline_id=producer_pipeline,
            details={"transfer_id": transfer_id, "filename": artifact_path.name, "sha256": digest, "rows": row_count},
        )
        return manifest

    def list_transfers(self) -> list[TransferManifest]:
        manifests: list[TransferManifest] = []
        for mfile in sorted(self.paths.transfers_dir.glob("*.openpipe-transfer.json"), reverse=True):
            try:
                manifest = TransferManifest.model_validate_json(mfile.read_text(encoding="utf-8"))
                data_file = self.paths.transfers_dir / manifest.filename
                if data_file.exists():
                    manifest.verified = self.sha256_file(data_file) == manifest.sha256
                else:
                    manifest.verified = False
                manifests.append(manifest)
            except Exception:
                continue
        return manifests

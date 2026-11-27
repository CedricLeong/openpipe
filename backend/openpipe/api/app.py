"""FastAPI application for OpenPipe local-first AI data pipeline workspace."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from openpipe import __version__
from openpipe.agent.maintainer import PipelineMaintainer
from openpipe.agent.runner import PipelineRunner
from openpipe.config import WorkspacePaths
from openpipe.governance.policy import GovernanceEngine
from openpipe.models import (
    ChatRequest,
    CreatePipelineRequest,
    CreateTransferRequest,
    FileUpdateRequest,
    SqlQueryRequest,
    UpdatePipelineRequest,
    utc_now_iso,
)
from openpipe.providers.registry import ProviderRegistry
from openpipe.scheduler import PipelineScheduler
from openpipe.storage import OpenPipeStore


def create_app(workspace_root: Path | None = None, enable_scheduler: bool = True) -> FastAPI:
    paths = WorkspacePaths(workspace_root).ensure()
    store = OpenPipeStore(paths)
    runner = PipelineRunner(store)
    maintainer = PipelineMaintainer(store, runner)
    governance = GovernanceEngine(store)
    scheduler = PipelineScheduler(store, runner, maintainer)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if enable_scheduler:
            scheduler.start()
        yield
        if enable_scheduler:
            await scheduler.stop()

    app = FastAPI(
        title="OpenPipe API",
        version=__version__,
        description="Local-first AI workspace for autonomous data pipelines",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ---- Health & Workspace ----

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": __version__,
            "workspace": str(paths.root),
            "pipelines_count": len(store.list_pipelines()),
            "pending_approvals": len(store.list_approvals(status="pending")),
        }

    @app.get("/api/providers")
    def list_providers() -> list[dict[str, Any]]:
        registry = ProviderRegistry(paths.load_settings())
        return [p.model_dump() for p in registry.list_providers()]

    @app.get("/api/settings")
    def get_settings() -> dict[str, Any]:
        raw = paths.load_settings()
        # Mask API keys on read while indicating whether they are set
        masked = dict(raw)
        for key in ("openai_api_key", "anthropic_api_key", "gemini_api_key"):
            val = raw.get(key, "")
            masked[f"{key}_set"] = bool(val)
            masked[key] = ("•" * 8 + val[-4:]) if len(val) > 4 else ("••••" if val else "")
        return masked

    @app.put("/api/settings")
    def update_settings(payload: dict[str, Any]) -> dict[str, Any]:
        current = paths.load_settings()
        for k, v in payload.items():
            if k.endswith("_set"):
                continue
            if k in ("openai_api_key", "anthropic_api_key", "gemini_api_key") and isinstance(v, str) and v.startswith("•"):
                continue
            current[k] = v
        paths.save_settings(current)
        store.record_audit(actor="user", action="settings.update", outcome="success")
        return get_settings()

    # ---- Pipelines ----

    @app.get("/api/pipelines")
    def list_pipelines() -> list[dict[str, Any]]:
        return [p.model_dump() for p in store.list_pipelines()]

    @app.post("/api/pipelines")
    async def create_pipeline(req: CreatePipelineRequest) -> dict[str, Any]:
        spec = await maintainer.create_pipeline(req)
        return spec.model_dump()

    @app.get("/api/pipelines/{pipeline_id}")
    def get_pipeline(pipeline_id: str) -> dict[str, Any]:
        spec = store.get_pipeline(pipeline_id)
        if not spec:
            raise HTTPException(status_code=404, detail="Pipeline not found")
        return spec.model_dump()

    @app.patch("/api/pipelines/{pipeline_id}")
    def update_pipeline(pipeline_id: str, req: UpdatePipelineRequest) -> dict[str, Any]:
        spec = store.get_pipeline(pipeline_id)
        if not spec:
            raise HTTPException(status_code=404, detail="Pipeline not found")
        for field, value in req.model_dump(exclude_none=True).items():
            setattr(spec, field, value)
        store.save_pipeline(spec)
        return spec.model_dump()

    @app.delete("/api/pipelines/{pipeline_id}")
    def delete_pipeline(pipeline_id: str) -> dict[str, Any]:
        deleted = store.delete_pipeline(pipeline_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Pipeline not found")
        store.record_audit(actor="user", action="pipeline.delete", outcome="success", pipeline_id=pipeline_id)
        return {"deleted": True, "id": pipeline_id}

    # ---- Pipeline Runs, Drift Simulation & Self-Healing ----

    @app.post("/api/pipelines/{pipeline_id}/run")
    async def run_pipeline(pipeline_id: str) -> dict[str, Any]:
        if not store.get_pipeline(pipeline_id):
            raise HTTPException(status_code=404, detail="Pipeline not found")
        run = await runner.run_pipeline(pipeline_id, trigger="manual")
        return run.model_dump()

    @app.get("/api/pipelines/{pipeline_id}/runs")
    def list_runs(pipeline_id: str) -> list[dict[str, Any]]:
        return [r.model_dump() for r in store.list_runs(pipeline_id)]

    @app.post("/api/pipelines/{pipeline_id}/simulate-drift")
    async def simulate_drift(pipeline_id: str) -> dict[str, Any]:
        if not store.get_pipeline(pipeline_id):
            raise HTTPException(status_code=404, detail="Pipeline not found")
        return await maintainer.simulate_schema_drift(pipeline_id)

    @app.post("/api/pipelines/{pipeline_id}/heal")
    async def heal_pipeline(pipeline_id: str) -> dict[str, Any]:
        if not store.get_pipeline(pipeline_id):
            raise HTTPException(status_code=404, detail="Pipeline not found")
        return await maintainer.heal_pipeline(pipeline_id)

    # ---- Chat with Persistent Pipeline Agent ----

    @app.get("/api/pipelines/{pipeline_id}/messages")
    def list_messages(pipeline_id: str) -> list[dict[str, Any]]:
        return [m.model_dump() for m in store.list_messages(pipeline_id)]

    @app.post("/api/pipelines/{pipeline_id}/chat")
    async def chat_pipeline(pipeline_id: str, req: ChatRequest) -> dict[str, Any]:
        if not store.get_pipeline(pipeline_id):
            raise HTTPException(status_code=404, detail="Pipeline not found")
        return await maintainer.chat(pipeline_id, req.message)

    # ---- Pipeline Workspace Files ----

    @app.get("/api/pipelines/{pipeline_id}/files")
    def get_files(pipeline_id: str) -> dict[str, str]:
        if not store.get_pipeline(pipeline_id):
            raise HTTPException(status_code=404, detail="Pipeline not found")
        return store.read_pipeline_files(pipeline_id)

    @app.put("/api/pipelines/{pipeline_id}/files/{filename}")
    def update_file(pipeline_id: str, filename: str, req: FileUpdateRequest) -> dict[str, Any]:
        if not store.get_pipeline(pipeline_id):
            raise HTTPException(status_code=404, detail="Pipeline not found")
        try:
            store.write_pipeline_file(pipeline_id, filename, req.content)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        store.record_audit(
            actor="user",
            action="file.update",
            outcome="success",
            pipeline_id=pipeline_id,
            details={"filename": filename},
        )
        return {"saved": True, "filename": filename}

    # ---- DuckDB Explorer ----

    @app.get("/api/pipelines/{pipeline_id}/tables")
    def list_tables(pipeline_id: str) -> dict[str, Any]:
        if not store.get_pipeline(pipeline_id):
            raise HTTPException(status_code=404, detail="Pipeline not found")
        snapshot, total_rows = runner.inspect_warehouse(pipeline_id)
        return {"tables": snapshot, "total_rows": total_rows}

    @app.post("/api/pipelines/{pipeline_id}/query")
    def query_warehouse(pipeline_id: str, req: SqlQueryRequest) -> dict[str, Any]:
        if not store.get_pipeline(pipeline_id):
            raise HTTPException(status_code=404, detail="Pipeline not found")
        safety = governance.check_sql_safety(req.sql)
        if not safety.allowed:
            raise HTTPException(status_code=403, detail=safety.reason)
        try:
            return runner.query_warehouse(pipeline_id, req.sql)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # ---- Shared Transfers (SHA-256 verified) ----

    @app.get("/api/transfers")
    def list_transfers() -> list[dict[str, Any]]:
        return [t.model_dump() for t in store.list_transfers()]

    @app.post("/api/transfers")
    def create_transfer(req: CreateTransferRequest) -> dict[str, Any]:
        try:
            manifest = runner.export_transfer(
                producer_pipeline=req.producer_pipeline,
                table_name=req.table_name,
                consumer_pipelines=req.consumer_pipelines,
                fmt=req.format,
            )
            return manifest.model_dump()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # ---- Governance Approvals & Audit Log ----

    @app.get("/api/approvals")
    def list_approvals(status: str | None = None) -> list[dict[str, Any]]:
        return [a.model_dump() for a in store.list_approvals(status=status)]

    @app.post("/api/approvals/{approval_id}/approve")
    async def approve_request(approval_id: str) -> dict[str, Any]:
        approval = store.get_approval(approval_id)
        if not approval:
            raise HTTPException(status_code=404, detail="Approval request not found")
        if approval.status != "pending":
            raise HTTPException(status_code=400, detail=f"Approval is already {approval.status}")
        return await maintainer.apply_approved_patch(approval)

    @app.post("/api/approvals/{approval_id}/reject")
    def reject_request(approval_id: str) -> dict[str, Any]:
        approval = store.get_approval(approval_id)
        if not approval:
            raise HTTPException(status_code=404, detail="Approval request not found")
        approval.status = "rejected"
        approval.resolved_at = utc_now_iso()
        store.save_approval(approval)
        store.record_audit(
            actor="user",
            action="approval.reject",
            outcome="denied",
            pipeline_id=approval.pipeline_id,
            details={"approval_id": approval.id},
        )
        return approval.model_dump()

    @app.get("/api/audit")
    def list_audit(limit: int = 100) -> list[dict[str, Any]]:
        return [e.model_dump() for e in store.list_audit(limit=limit)]

    # Serve built React frontend if available
    web_dist = Path(__file__).resolve().parents[3] / "web" / "dist"
    if web_dist.exists():
        app.mount("/", StaticFiles(directory=str(web_dist), html=True), name="static")

    return app


app = create_app()

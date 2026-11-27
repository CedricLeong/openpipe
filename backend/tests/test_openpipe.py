"""End-to-end tests for OpenPipe backend: dlt+DuckDB execution, self-healing, transfers, governance."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from openpipe.api.app import create_app


def test_full_pipeline_lifecycle_and_self_healing(tmp_path: Path) -> None:
    app = create_app(workspace_root=tmp_path / "OpenPipe", enable_scheduler=False)
    client = TestClient(app)

    # 1. Health & providers
    health = client.get("/api/health").json()
    assert health["status"] == "ok"
    providers = client.get("/api/providers").json()
    assert any(p["id"] == "builtin" for p in providers)

    # 2. Create pipeline
    resp = client.post(
        "/api/pipelines",
        json={
            "name": "Orders Revenue",
            "prompt": "Ingest e-commerce orders into DuckDB and compute daily revenue",
            "provider": "builtin",
            "auto_heal": "auto",
        },
    )
    assert resp.status_code == 200
    pipeline = resp.json()
    pid = pipeline["id"]

    # 3. Run pipeline (real dlt + DuckDB execution)
    run_resp = client.post(f"/api/pipelines/{pid}/run")
    assert run_resp.status_code == 200
    run_data = run_resp.json()
    assert run_data["status"] == "success", run_data["stderr"]
    assert run_data["rows_loaded"] > 0
    assert "analytics.daily_revenue" in run_data["tables_snapshot"]

    # 4. Query DuckDB warehouse
    q_resp = client.post(
        f"/api/pipelines/{pid}/query",
        json={"sql": "SELECT COUNT(*) AS cnt FROM analytics.daily_revenue"},
    )
    assert q_resp.status_code == 200
    assert q_resp.json()["rows"][0][0] > 0

    # 5. Publish SHA-256 verified Shared Transfer
    tr_resp = client.post(
        "/api/transfers",
        json={
            "producer_pipeline": pid,
            "table_name": "analytics.daily_revenue",
            "consumer_pipelines": ["finance-bi"],
            "format": "parquet",
        },
    )
    assert tr_resp.status_code == 200
    tr = tr_resp.json()
    assert tr["verified"] is True
    assert len(tr["sha256"]) == 64

    transfers = client.get("/api/transfers").json()
    assert len(transfers) == 1
    assert transfers[0]["verified"] is True

    # 6. Simulate schema drift -> fails -> AI auto-heal -> succeeds!
    drift_resp = client.post(f"/api/pipelines/{pid}/simulate-drift")
    assert drift_resp.status_code == 200
    assert drift_resp.json()["run"]["status"] == "failed"

    heal_resp = client.post(f"/api/pipelines/{pid}/heal")
    assert heal_resp.status_code == 200
    heal_data = heal_resp.json()
    assert heal_data["status"] == "healed"
    assert heal_data["run"]["status"] == "success"

    # Memory should record the incident
    files = client.get(f"/api/pipelines/{pid}/files").json()
    assert "Self-Healing Incident" in files["memory.md"]
    assert "total_amount_usd" in files["transform.sql"]


def test_governance_approval_gate(tmp_path: Path) -> None:
    app = create_app(workspace_root=tmp_path / "OpenPipe", enable_scheduler=False)
    client = TestClient(app)

    pid = client.post(
        "/api/pipelines",
        json={
            "name": "Gated Repo Pipeline",
            "prompt": "Track GitHub repo stars and merged PRs",
            "provider": "builtin",
            "auto_heal": "require_approval",
        },
    ).json()["id"]

    assert client.post(f"/api/pipelines/{pid}/run").json()["status"] == "success"
    assert client.post(f"/api/pipelines/{pid}/simulate-drift").json()["run"]["status"] == "failed"

    # Heal should queue an approval instead of immediately patching
    heal_res = client.post(f"/api/pipelines/{pid}/heal").json()
    assert heal_res["status"] == "pending_approval"
    approval_id = heal_res["approval"]["id"]

    # Approving applies the patch and verifies the run
    approved = client.post(f"/api/approvals/{approval_id}/approve").json()
    assert approved["status"] == "healed"
    assert approved["run"]["status"] == "success"

    # Audit log captures governance trail
    audit = client.get("/api/audit").json()
    actions = [e["action"] for e in audit]
    assert "auto_heal" in actions
    assert "approval.approve" in actions

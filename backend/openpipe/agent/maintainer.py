"""Autonomous AI Pipeline Maintainer: creates, evolves, and self-heals data pipelines."""

from __future__ import annotations

import difflib
import json
import re
import uuid
from typing import Any

from openpipe.agent.runner import PipelineRunner
from openpipe.governance.policy import GovernanceEngine
from openpipe.models import (
    ApprovalRequest,
    CreatePipelineRequest,
    PipelineSpec,
    RunRecord,
    utc_now_iso,
)
from openpipe.providers.registry import ProviderRegistry
from openpipe.storage import OpenPipeStore


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    slug = slug[:36].strip("-") or "pipeline"
    return f"{slug}-{uuid.uuid4().hex[:4]}"


def _extract_json_block(text: str) -> dict[str, Any] | None:
    """Extract a JSON object from an LLM response (fenced or raw)."""
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    candidate = fence.group(1) if fence else text
    try:
        parsed = json.loads(candidate)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        start = candidate.find("{")
        end = candidate.rfind("}")
        if start != -1 and end != -1 and end > start:
            try:
                parsed = json.loads(candidate[start : end + 1])
                return parsed if isinstance(parsed, dict) else None
            except Exception:
                return None
    return None


def _unified_diff(filename: str, old: str, new: str) -> str:
    lines = list(
        difflib.unified_diff(
            old.splitlines(),
            new.splitlines(),
            fromfile=f"a/{filename}",
            tofile=f"b/{filename}",
            lineterm="",
        )
    )
    return "\n".join(lines[:120])


def _default_pipeline_code(prompt: str, name: str) -> tuple[str, str, str]:
    """Generate a working dlt + DuckDB pipeline tailored to the prompt for offline/builtin mode."""
    lower = prompt.lower()

    if any(k in lower for k in ("github", "repo", "star", "commit", "issue")):
        extract_py = '''"""AI-generated dlt + DuckDB ingestion pipeline for repository activity."""

import os
from datetime import datetime, timedelta, timezone
import dlt

DB_PATH = os.environ["OPENPIPE_DUCKDB_PATH"]


@dlt.resource(name="repo_events", write_disposition="replace")
def repo_events():
    base = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    samples = [
        ("openpipe/core", "star", "alice", 1),
        ("openpipe/core", "pr_merged", "bob", 1),
        ("openpipe/core", "issue_closed", "carol", 1),
        ("openpipe/connectors", "star", "dave", 1),
        ("openpipe/connectors", "star", "erin", 1),
        ("openpipe/ui", "pr_merged", "frank", 1),
    ]
    for i in range(18):
        repo, etype, actor, weight = samples[i % len(samples)]
        yield {
            "event_id": f"evt_{1000 + i}",
            "repo": repo,
            "event_type": etype,
            "actor": actor,
            "weight": weight,
            "occurred_at": (base - timedelta(days=i % 6)).isoformat(),
        }


def main() -> None:
    pipeline = dlt.pipeline(
        pipeline_name="repo_activity",
        destination=dlt.destinations.duckdb(DB_PATH),
        dataset_name="raw",
    )
    info = pipeline.run(repo_events())
    print(f"Loaded repo_events via dlt: {info}")


if __name__ == "__main__":
    main()
'''
        transform_sql = """-- AI-maintained DuckDB transformation layer
CREATE SCHEMA IF NOT EXISTS analytics;

CREATE OR REPLACE TABLE analytics.daily_repo_activity AS
SELECT
    CAST(occurred_at AS DATE) AS event_date,
    repo,
    COUNT(*) AS total_events,
    SUM(CASE WHEN event_type = 'star' THEN 1 ELSE 0 END) AS stars,
    SUM(CASE WHEN event_type = 'pr_merged' THEN 1 ELSE 0 END) AS prs_merged
FROM raw.repo_events
GROUP BY 1, 2
ORDER BY 1 DESC, 3 DESC;
"""
    else:
        extract_py = '''"""AI-generated dlt + DuckDB ingestion pipeline."""

import os
from datetime import datetime, timedelta, timezone
import dlt

DB_PATH = os.environ["OPENPIPE_DUCKDB_PATH"]


@dlt.resource(name="orders", write_disposition="replace")
def orders_source():
    """Sample structured orders stream loaded via dlt into DuckDB."""
    base = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    regions = ["us-east", "us-west", "eu-central", "ap-south"]
    channels = ["web", "mobile", "api", "partner"]
    for i in range(24):
        yield {
            "order_id": f"ORD-{2000 + i}",
            "customer_id": f"CUST-{(i % 8) + 1:03d}",
            "region": regions[i % len(regions)],
            "channel": channels[i % len(channels)],
            "amount_usd": round(45.0 + (i * 17.35) % 320.0, 2),
            "status": "completed" if i % 7 != 0 else "refunded",
            "created_at": (base - timedelta(days=i % 7)).isoformat(),
        }


def main() -> None:
    pipeline = dlt.pipeline(
        pipeline_name="openpipe_orders",
        destination=dlt.destinations.duckdb(DB_PATH),
        dataset_name="raw",
    )
    info = pipeline.run(orders_source())
    print(f"Loaded orders via dlt into DuckDB: {info}")


if __name__ == "__main__":
    main()
'''
        transform_sql = """-- AI-maintained DuckDB transformation layer
CREATE SCHEMA IF NOT EXISTS analytics;

CREATE OR REPLACE TABLE analytics.daily_revenue AS
SELECT
    CAST(created_at AS DATE) AS order_date,
    region,
    COUNT(*) AS order_count,
    ROUND(SUM(CASE WHEN status = 'completed' THEN amount_usd ELSE 0 END), 2) AS net_revenue_usd,
    ROUND(AVG(amount_usd), 2) AS avg_order_value_usd
FROM raw.orders
GROUP BY 1, 2
ORDER BY 1 DESC, 4 DESC;

CREATE OR REPLACE TABLE analytics.channel_summary AS
SELECT
    channel,
    COUNT(*) AS orders,
    ROUND(SUM(amount_usd), 2) AS gross_revenue_usd
FROM raw.orders
GROUP BY 1
ORDER BY 3 DESC;
"""

    memory_md = f"""# Pipeline Maintainer Memory — {name}

## Initial Specification
- **User Prompt**: {prompt}
- **Engine**: Python `dlt` -> local DuckDB (`warehouse.duckdb`) -> SQL `analytics` schema.
- **Invariants**: Keep `raw.*` tables append/replace safe and keep `analytics.*` idempotent (`CREATE OR REPLACE TABLE`).
"""
    return extract_py, transform_sql, memory_md


class PipelineMaintainer:
    """Persistent AI teammate that builds, updates, and self-heals a data pipeline."""

    def __init__(self, store: OpenPipeStore, runner: PipelineRunner) -> None:
        self.store = store
        self.runner = runner
        self.governance = GovernanceEngine(store)

    def _registry(self) -> ProviderRegistry:
        return ProviderRegistry(self.store.paths.load_settings())

    async def create_pipeline(self, req: CreatePipelineRequest) -> PipelineSpec:
        registry = self._registry()
        provider = registry.resolve(req.provider)
        inferred_name = req.name or " ".join(req.prompt.strip().split()[:5]).title()

        extract_py, transform_sql, memory_md = _default_pipeline_code(req.prompt, inferred_name)
        description = req.prompt.strip()
        used_provider = provider.provider_id
        used_model = req.model or provider.default_model

        if provider.provider_id != "builtin":
            system_prompt = (
                "You are an expert AI Data Engineer inside OpenPipe. "
                "Generate a self-contained, immediately runnable Python + dlt + DuckDB data pipeline. "
                "Return ONLY valid JSON with keys: name, description, extract_load_py, transform_sql, memory_notes. "
                "Rules for extract_load_py: read os.environ['OPENPIPE_DUCKDB_PATH'], load data into DuckDB "
                "(using `dlt` with `dlt.destinations.duckdb(db_path)` into dataset_name='raw', or duckdb directly). "
                "If the prompt references an external API without credentials, include realistic sample/fallback data so it runs locally without failing. "
                "Rules for transform_sql: DuckDB SQL creating schema `analytics` and `CREATE OR REPLACE TABLE analytics.<name>`."
            )
            try:
                resp = await provider.complete(
                    system_prompt=system_prompt,
                    user_prompt=f"Create a data pipeline for: {req.prompt}",
                    model=req.model or None,
                )
                parsed = _extract_json_block(resp.text)
                if parsed and parsed.get("extract_load_py"):
                    inferred_name = req.name or str(parsed.get("name") or inferred_name)
                    description = str(parsed.get("description") or description)
                    extract_py = str(parsed["extract_load_py"])
                    transform_sql = str(parsed.get("transform_sql") or transform_sql)
                    notes = str(parsed.get("memory_notes") or "")
                    if notes:
                        memory_md += f"\n## Architect Notes\n{notes}\n"
                    used_provider = resp.provider
                    used_model = resp.model
            except Exception as exc:
                memory_md += f"\n## Fallback Note\nProvider `{provider.provider_id}` returned an error during scaffolding ({exc}); initialized with local dlt+DuckDB template.\n"

        pipeline_id = _slugify(inferred_name)
        spec = PipelineSpec(
            id=pipeline_id,
            name=inferred_name,
            description=description,
            provider=req.provider,
            model=req.model or used_model,
            schedule_minutes=req.schedule_minutes,
            auto_heal=req.auto_heal,
        )
        self.store.save_pipeline(spec)
        self.store.write_pipeline_file(pipeline_id, "extract_load.py", extract_py)
        self.store.write_pipeline_file(pipeline_id, "transform.sql", transform_sql)
        self.store.write_pipeline_file(pipeline_id, "memory.md", memory_md)

        self.store.add_message(
            pipeline_id,
            "system",
            f"Initialized pipeline workspace `{pipeline_id}` using `{used_provider}` ({used_model}).",
        )
        self.store.add_message(
            pipeline_id,
            "assistant",
            f"I've built **{spec.name}** (`extract_load.py` + `transform.sql`) backed by local DuckDB. "
            f"Click **Run Now** to load data and inspect the tables, or ask me to modify the schema, add metrics, or publish a Shared Transfer.",
        )
        self.store.record_audit(
            actor=f"agent:{used_provider}",
            action="pipeline.create",
            outcome="success",
            pipeline_id=pipeline_id,
            details={"name": spec.name, "provider": used_provider, "model": used_model},
        )
        return spec

    async def simulate_schema_drift(self, pipeline_id: str) -> dict[str, Any]:
        """Inject a realistic upstream schema drift into extract_load.py so the user can test AI self-healing."""
        spec = self.store.get_pipeline(pipeline_id)
        if not spec:
            raise ValueError(f"Pipeline '{pipeline_id}' not found")

        files = self.store.read_pipeline_files(pipeline_id)
        el = files.get("extract_load.py", "")
        if "amount_usd" in el:
            drifted = el.replace('"amount_usd"', '"total_amount_usd"')
            drift_desc = "Upstream source renamed column `amount_usd` -> `total_amount_usd`."
        elif "event_type" in el:
            drifted = el.replace('"event_type"', '"kind"')
            drift_desc = "Upstream source renamed column `event_type` -> `kind`."
        else:
            drifted = el + "\n# Simulated upstream drift\nraise RuntimeError('SchemaDriftError: unexpected column rename in upstream payload')\n"
            drift_desc = "Upstream payload threw `SchemaDriftError`."

        self.store.write_pipeline_file(pipeline_id, "extract_load.py", drifted)
        # Drop existing raw schema so dlt recreates the table with the drifted upstream columns
        db_path = self.runner.duckdb_path(pipeline_id)
        if db_path.exists():
            import duckdb

            conn = duckdb.connect(str(db_path))
            try:
                conn.execute("DROP SCHEMA IF EXISTS raw CASCADE")
            finally:
                conn.close()
        self.store.add_message(
            pipeline_id,
            "system",
            f"Simulated upstream schema drift: {drift_desc}",
        )
        run = await self.runner.run_pipeline(pipeline_id, trigger="manual")
        return {"drift": drift_desc, "run": run.model_dump()}

    async def heal_pipeline(self, pipeline_id: str) -> dict[str, Any]:
        """Diagnose the latest failed run, propose/apply a fix (respecting governance), and re-verify."""
        spec = self.store.get_pipeline(pipeline_id)
        if not spec:
            raise ValueError(f"Pipeline '{pipeline_id}' not found")

        latest = self.store.get_latest_run(pipeline_id)
        if not latest or latest.status != "failed":
            return {"status": "noop", "message": "Latest run is not in a failed state; no healing needed."}

        spec.status = "healing"
        self.store.save_pipeline(spec)

        files = self.store.read_pipeline_files(pipeline_id)
        old_el = files.get("extract_load.py", "")
        old_sql = files.get("transform.sql", "")
        memory = files.get("memory.md", "")

        registry = self._registry()
        provider = registry.resolve(spec.provider)
        pdir = self.store.paths.pipeline_dir(pipeline_id)

        diagnosis = ""
        summary = ""
        new_el = old_el
        new_sql = old_sql
        memory_note = ""

        if provider.provider_id != "builtin":
            system_prompt = (
                "You are an autonomous AI Data Pipeline Maintainer repairing a broken pipeline. "
                "Analyze the error traceback, extract_load.py, transform.sql, and memory.md. "
                "Return ONLY valid JSON with keys: diagnosis, summary, extract_load_py, transform_sql, memory_note. "
                "Fix the root cause cleanly while preserving downstream analytics column names whenever possible."
            )
            user_prompt = (
                f"Pipeline: {spec.name} ({spec.id})\n"
                f"Error Summary: {latest.error_summary}\n"
                f"Stderr:\n{latest.stderr}\n\n"
                f"--- extract_load.py ---\n{old_el}\n\n"
                f"--- transform.sql ---\n{old_sql}\n\n"
                f"--- memory.md ---\n{memory}\n"
            )
            try:
                resp = await provider.complete(
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    model=spec.model or None,
                    workspace_dir=pdir,
                )
                parsed = _extract_json_block(resp.text)
                if parsed:
                    diagnosis = str(parsed.get("diagnosis") or "")
                    summary = str(parsed.get("summary") or "Applied AI self-healing patch.")
                    new_el = str(parsed.get("extract_load_py") or old_el)
                    new_sql = str(parsed.get("transform_sql") or old_sql)
                    memory_note = str(parsed.get("memory_note") or diagnosis)
            except Exception as exc:
                diagnosis = f"LLM provider error ({exc}); falling back to local heuristic healer."

        # Built-in / heuristic self-healer for schema drift & common SQL/Python failures
        if new_el == old_el and new_sql == old_sql:
            err_blob = f"{latest.error_summary or ''}\n{latest.stderr}"
            if "amount_usd" in err_blob and "total_amount_usd" in old_el:
                diagnosis = (
                    "Detected upstream schema drift: `raw.orders.amount_usd` was renamed to `total_amount_usd`, "
                    "breaking `transform.sql`."
                )
                summary = "Updated `transform.sql` to read `total_amount_usd` while preserving downstream `analytics` metrics."
                new_sql = old_sql.replace("amount_usd", "total_amount_usd")
                memory_note = "Upstream renamed `orders.amount_usd` -> `total_amount_usd`. Mapped in `transform.sql`."
            elif "event_type" in err_blob and '"kind"' in old_el:
                diagnosis = (
                    "Detected upstream schema drift: `raw.repo_events.event_type` was renamed to `kind`, "
                    "breaking `transform.sql`."
                )
                summary = "Updated `transform.sql` to reference `kind` instead of `event_type`."
                new_sql = old_sql.replace("event_type", "kind")
                memory_note = "Upstream renamed `repo_events.event_type` -> `kind`. Updated `transform.sql`."
            elif "SchemaDriftError" in old_el:
                diagnosis = "Found injected `SchemaDriftError` in `extract_load.py`."
                summary = "Removed simulated drift exception from `extract_load.py`."
                new_el = "\n".join(
                    line for line in old_el.splitlines() if "SchemaDriftError" not in line and "Simulated upstream drift" not in line
                ) + "\n"
                memory_note = "Cleared simulated upstream drift error in `extract_load.py`."
            else:
                spec.status = "failed"
                self.store.save_pipeline(spec)
                msg = (
                    "Could not automatically repair this error with the built-in local healer. "
                    "Configure an LLM provider (Anthropic, OpenAI, Gemini, Ollama, or Claude Code CLI) in Settings for full AI debugging."
                )
                self.store.add_message(pipeline_id, "assistant", msg)
                return {"status": "needs_llm", "message": msg}

        diff_parts = []
        if new_el != old_el:
            diff_parts.append(_unified_diff("extract_load.py", old_el, new_el))
        if new_sql != old_sql:
            diff_parts.append(_unified_diff("transform.sql", old_sql, new_sql))
        diff_preview = "\n\n".join(p for p in diff_parts if p)

        decision = self.governance.check_code_patch(
            spec=spec,
            action_type="auto_heal",
            summary=summary,
            diff_preview=diff_preview,
            payload={
                "extract_load.py": new_el,
                "transform.sql": new_sql,
                "diagnosis": diagnosis,
                "memory_note": memory_note,
            },
        )

        if decision.requires_approval and decision.approval:
            spec.status = "failed"
            self.store.save_pipeline(spec)
            self.store.add_message(
                pipeline_id,
                "assistant",
                f"**Diagnosis:** {diagnosis}\n\n"
                f"I prepared a fix (`{summary}`), but governance policy requires human approval before patching code. "
                f"Approve request `{decision.approval.id}` in the **Approvals** tab to apply and re-run.",
                metadata={"approval_id": decision.approval.id, "diff": diff_preview},
            )
            return {
                "status": "pending_approval",
                "diagnosis": diagnosis,
                "approval": decision.approval.model_dump(),
            }

        if not decision.allowed:
            spec.status = "failed"
            self.store.save_pipeline(spec)
            return {"status": "denied", "message": decision.reason}

        # Apply patch, update memory, and re-run to verify!
        return await self._apply_patch_and_verify(
            spec=spec,
            new_el=new_el,
            new_sql=new_sql,
            diagnosis=diagnosis,
            summary=summary,
            memory_note=memory_note,
            diff_preview=diff_preview,
        )

    async def apply_approved_patch(self, approval: ApprovalRequest) -> dict[str, Any]:
        spec = self.store.get_pipeline(approval.pipeline_id)
        if not spec:
            raise ValueError(f"Pipeline '{approval.pipeline_id}' not found")

        payload = approval.payload
        approval.status = "approved"
        approval.resolved_at = utc_now_iso()
        self.store.save_approval(approval)
        self.store.record_audit(
            actor="user",
            action="approval.approve",
            outcome="allowed",
            pipeline_id=spec.id,
            details={"approval_id": approval.id, "summary": approval.summary},
        )
        return await self._apply_patch_and_verify(
            spec=spec,
            new_el=str(payload.get("extract_load.py", "")),
            new_sql=str(payload.get("transform.sql", "")),
            diagnosis=str(payload.get("diagnosis", approval.summary)),
            summary=approval.summary,
            memory_note=str(payload.get("memory_note", approval.summary)),
            diff_preview=approval.diff_preview,
        )

    async def _apply_patch_and_verify(
        self,
        spec: PipelineSpec,
        new_el: str,
        new_sql: str,
        diagnosis: str,
        summary: str,
        memory_note: str,
        diff_preview: str,
    ) -> dict[str, Any]:
        if new_el:
            self.store.write_pipeline_file(spec.id, "extract_load.py", new_el)
        if new_sql:
            self.store.write_pipeline_file(spec.id, "transform.sql", new_sql)
        self.store.append_memory(spec.id, "Self-Healing Incident", f"{diagnosis}\n\nFix: {memory_note or summary}")

        verify_run: RunRecord = await self.runner.run_pipeline(spec.id, trigger="heal_verify")
        outcome = "healed" if verify_run.status == "success" else "heal_failed"
        self.store.add_message(
            spec.id,
            "assistant",
            f"**Self-Healing {'Succeeded' if outcome == 'healed' else 'Attempted'}**\n\n"
            f"- **Diagnosis:** {diagnosis}\n"
            f"- **Fix:** {summary}\n"
            f"- **Verification Run:** `{verify_run.id}` -> **{verify_run.status}** ({verify_run.rows_loaded} rows)",
            metadata={"run_id": verify_run.id, "diff": diff_preview},
        )
        return {
            "status": outcome,
            "diagnosis": diagnosis,
            "summary": summary,
            "diff": diff_preview,
            "run": verify_run.model_dump(),
        }

    async def chat(self, pipeline_id: str, user_message: str) -> dict[str, Any]:
        """Interactive chat with the pipeline's persistent AI maintainer."""
        spec = self.store.get_pipeline(pipeline_id)
        if not spec:
            raise ValueError(f"Pipeline '{pipeline_id}' not found")

        self.store.add_message(pipeline_id, "user", user_message)
        lower = user_message.lower().strip()

        # Quick natural-language command shortcuts that work even offline
        if any(k in lower for k in ("run now", "run pipeline", "execute pipeline")):
            run = await self.runner.run_pipeline(pipeline_id, trigger="chat")
            reply = f"Executed pipeline `{spec.name}` (`{run.id}`): **{run.status}** — {run.rows_loaded} rows across {len(run.tables_snapshot)} tables in {run.duration_ms}ms."
            msg = self.store.add_message(pipeline_id, "assistant", reply, metadata={"run_id": run.id})
            return {"message": msg.model_dump(), "run": run.model_dump()}

        if any(k in lower for k in ("heal", "fix the error", "repair pipeline")):
            res = await self.heal_pipeline(pipeline_id)
            return {"heal_result": res}

        files = self.store.read_pipeline_files(pipeline_id)
        latest = self.store.get_latest_run(pipeline_id)
        registry = self._registry()
        provider = registry.resolve(spec.provider)
        pdir = self.store.paths.pipeline_dir(pipeline_id)

        if provider.provider_id != "builtin":
            system_prompt = (
                "You are the persistent AI Maintainer for an OpenPipe data pipeline. "
                "Answer the user's question clearly, or if they ask to modify the pipeline, return JSON with keys: "
                "reply, extract_load_py (optional), transform_sql (optional), memory_note (optional). "
                "If no code change is needed, you may reply in plain markdown."
            )
            context = (
                f"Pipeline: {spec.name} ({spec.id})\nStatus: {spec.status}\nTables: {spec.tables}\n"
                f"Last Error: {spec.last_error}\n\n"
                f"--- extract_load.py ---\n{files.get('extract_load.py', '')}\n\n"
                f"--- transform.sql ---\n{files.get('transform.sql', '')}\n\n"
                f"--- memory.md ---\n{files.get('memory.md', '')}\n"
            )
            try:
                resp = await provider.complete(
                    system_prompt=system_prompt,
                    user_prompt=f"{context}\nUser request: {user_message}",
                    model=spec.model or None,
                    workspace_dir=pdir,
                )
                parsed = _extract_json_block(resp.text)
                if parsed and parsed.get("reply"):
                    reply_text = str(parsed["reply"])
                    if parsed.get("extract_load_py"):
                        self.store.write_pipeline_file(pipeline_id, "extract_load.py", str(parsed["extract_load_py"]))
                    if parsed.get("transform_sql"):
                        self.store.write_pipeline_file(pipeline_id, "transform.sql", str(parsed["transform_sql"]))
                    if parsed.get("memory_note"):
                        self.store.append_memory(pipeline_id, "User Change Request", str(parsed["memory_note"]))
                    msg = self.store.add_message(pipeline_id, "assistant", reply_text)
                    return {"message": msg.model_dump()}

                msg = self.store.add_message(pipeline_id, "assistant", resp.text)
                return {"message": msg.model_dump()}
            except Exception as exc:
                fallback = f"Provider `{provider.provider_id}` returned an error: `{exc}`."
                msg = self.store.add_message(pipeline_id, "assistant", fallback)
                return {"message": msg.model_dump()}

        # Built-in helpful summary when no external API key is configured
        tables_str = ", ".join(f"`{t}`" for t in spec.tables) if spec.tables else "none yet (run the pipeline first)"
        reply = (
            f"I'm the persistent maintainer for **{spec.name}** (running in Built-in Local Mode).\n\n"
            f"- **Current status:** `{spec.status}` ({spec.row_count} total rows)\n"
            f"- **DuckDB tables:** {tables_str}\n"
            f"- **Last run:** `{latest.id if latest else 'none'}`\n\n"
            f"You can say **\"run pipeline\"** or **\"heal\"** right here, edit `extract_load.py` / `transform.sql` directly in the **Code & Memory** tab, "
            f"or add an OpenAI / Anthropic / Gemini / Ollama / Claude Code CLI provider in **Settings** for full natural-language SQL & Python authoring."
        )
        msg = self.store.add_message(pipeline_id, "assistant", reply)
        return {"message": msg.model_dump()}

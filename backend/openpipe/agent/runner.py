"""Local-first Python/dlt + DuckDB pipeline execution engine."""

from __future__ import annotations

import asyncio
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Any

import duckdb

from openpipe.models import RunRecord, TransferManifest, utc_now_iso
from openpipe.storage import OpenPipeStore


class PipelineRunner:
    """Runs extract_load.py and transform.sql inside a pipeline's isolated workspace."""

    def __init__(self, store: OpenPipeStore) -> None:
        self.store = store

    def duckdb_path(self, pipeline_id: str) -> Path:
        return self.store.paths.pipeline_dir(pipeline_id) / "warehouse.duckdb"

    async def run_pipeline(
        self,
        pipeline_id: str,
        trigger: str = "manual",
    ) -> RunRecord:
        spec = self.store.get_pipeline(pipeline_id)
        if not spec:
            raise ValueError(f"Pipeline '{pipeline_id}' not found")

        pdir = self.store.paths.pipeline_dir(pipeline_id)
        db_path = self.duckdb_path(pipeline_id)
        run = RunRecord(
            id=f"run_{uuid.uuid4().hex[:10]}",
            pipeline_id=pipeline_id,
            trigger=trigger,  # type: ignore[arg-type]
            status="running",
        )
        spec.status = "running"
        self.store.save_pipeline(spec)
        self.store.save_run(run)

        started = time.perf_counter()
        stdout_parts: list[str] = []
        stderr_parts: list[str] = []

        try:
            # 1. Execute extract_load.py if present
            el_file = pdir / "extract_load.py"
            if el_file.exists() and el_file.read_text(encoding="utf-8").strip():
                env = os.environ.copy()
                env["OPENPIPE_PIPELINE_ID"] = pipeline_id
                env["OPENPIPE_WORKSPACE_DIR"] = str(pdir)
                env["OPENPIPE_DUCKDB_PATH"] = str(db_path)
                env["OPENPIPE_TRANSFERS_DIR"] = str(self.store.paths.transfers_dir)

                proc = await asyncio.create_subprocess_exec(
                    sys.executable,
                    str(el_file),
                    cwd=str(pdir),
                    env=env,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                out_b, err_b = await asyncio.wait_for(proc.communicate(), timeout=180.0)
                out_s = out_b.decode(errors="replace")
                err_s = err_b.decode(errors="replace")
                if out_s:
                    stdout_parts.append(f"[extract_load.py]\n{out_s}")
                if err_s:
                    stderr_parts.append(f"[extract_load.py stderr]\n{err_s}")
                if proc.returncode != 0:
                    raise RuntimeError(f"extract_load.py failed (exit {proc.returncode}):\n{err_s or out_s}")

            # 2. Execute transform.sql against DuckDB if present
            sql_file = pdir / "transform.sql"
            if sql_file.exists():
                sql_text = sql_file.read_text(encoding="utf-8").strip()
                if sql_text:
                    conn = duckdb.connect(str(db_path))
                    try:
                        conn.execute(sql_text)
                        stdout_parts.append("[transform.sql]\nExecuted SQL transformations successfully.")
                    finally:
                        conn.close()

            # 3. Introspect DuckDB tables & row counts
            tables_snapshot, total_rows = self.inspect_warehouse(pipeline_id)
            run.status = "success"
            run.rows_loaded = total_rows
            run.tables_snapshot = tables_snapshot
            run.stdout = "\n".join(stdout_parts).strip()
            run.stderr = "\n".join(stderr_parts).strip()

            spec.status = "healthy"
            spec.last_error = None
            spec.row_count = total_rows
            spec.tables = sorted(tables_snapshot.keys())

        except Exception as exc:
            err_msg = str(exc)
            stderr_parts.append(err_msg)
            run.status = "failed"
            run.stdout = "\n".join(stdout_parts).strip()
            run.stderr = "\n".join(stderr_parts).strip()
            run.error_summary = err_msg.splitlines()[-1] if err_msg else "Pipeline execution failed"

            spec.status = "failed"
            spec.last_error = run.error_summary

        finally:
            run.finished_at = utc_now_iso()
            run.duration_ms = int((time.perf_counter() - started) * 1000)
            spec.last_run_at = run.finished_at
            self.store.save_run(run)
            self.store.save_pipeline(spec)
            self.store.record_audit(
                actor=f"runner:{trigger}",
                action="pipeline.run",
                outcome="success" if run.status == "success" else "error",
                pipeline_id=pipeline_id,
                details={
                    "run_id": run.id,
                    "duration_ms": run.duration_ms,
                    "rows_loaded": run.rows_loaded,
                    "error": run.error_summary,
                },
            )

        return run

    def inspect_warehouse(self, pipeline_id: str) -> tuple[dict[str, list[dict[str, str]]], int]:
        db_path = self.duckdb_path(pipeline_id)
        if not db_path.exists():
            return {}, 0

        conn = duckdb.connect(str(db_path), read_only=True)
        try:
            rows = conn.execute(
                """
                SELECT table_schema, table_name
                FROM information_schema.tables
                WHERE table_schema NOT IN ('information_schema', 'pg_catalog')
                  AND table_name NOT LIKE '_dlt_%'
                ORDER BY table_schema, table_name
                """
            ).fetchall()

            snapshot: dict[str, list[dict[str, str]]] = {}
            total_rows = 0
            for schema_name, table_name in rows:
                fq = f"{schema_name}.{table_name}" if schema_name != "main" else table_name
                cols = conn.execute(
                    """
                    SELECT column_name, data_type
                    FROM information_schema.columns
                    WHERE table_schema = ? AND table_name = ?
                    ORDER BY ordinal_position
                    """,
                    [schema_name, table_name],
                ).fetchall()
                snapshot[fq] = [{"name": c[0], "type": c[1]} for c in cols]
                count = conn.execute(f'SELECT COUNT(*) FROM "{schema_name}"."{table_name}"').fetchone()[0]
                total_rows += int(count)
            return snapshot, total_rows
        finally:
            conn.close()

    def query_warehouse(self, pipeline_id: str, sql: str, limit: int = 200) -> dict[str, Any]:
        db_path = self.duckdb_path(pipeline_id)
        if not db_path.exists():
            raise ValueError("Warehouse has not been initialized yet. Run the pipeline first.")

        conn = duckdb.connect(str(db_path), read_only=True)
        try:
            cur = conn.execute(sql)
            columns = [desc[0] for desc in (cur.description or [])]
            raw_rows = cur.fetchmany(limit)
            rows = [
                [str(v) if not isinstance(v, (int, float, bool, type(None))) else v for v in r]
                for r in raw_rows
            ]
            return {"columns": columns, "rows": rows, "row_count": len(rows)}
        finally:
            conn.close()

    def export_transfer(
        self,
        producer_pipeline: str,
        table_name: str,
        consumer_pipelines: list[str] | None = None,
        fmt: str = "parquet",
    ) -> TransferManifest:
        db_path = self.duckdb_path(producer_pipeline)
        if not db_path.exists():
            raise ValueError(f"Warehouse for pipeline '{producer_pipeline}' does not exist.")

        safe_table = table_name.replace('"', "")
        ts = utc_now_iso()[:19].replace(":", "").replace("-", "")
        ext = "parquet" if fmt == "parquet" else "csv"
        filename = f"{producer_pipeline}__{safe_table.replace('.', '_')}__{ts}.{ext}"
        out_path = self.store.paths.transfers_dir / filename

        conn = duckdb.connect(str(db_path), read_only=True)
        try:
            if "." in safe_table:
                schema, tbl = safe_table.split(".", 1)
                quoted = f'"{schema}"."{tbl}"'
            else:
                schema, tbl = "main", safe_table
                quoted = f'"{tbl}"'

            row_count = int(conn.execute(f"SELECT COUNT(*) FROM {quoted}").fetchone()[0])
            cols = conn.execute(
                """
                SELECT column_name, data_type
                FROM information_schema.columns
                WHERE table_schema = ? AND table_name = ?
                ORDER BY ordinal_position
                """,
                [schema, tbl],
            ).fetchall()
            schema_columns = [{"name": c[0], "type": c[1]} for c in cols]

            if fmt == "parquet":
                conn.execute(f"COPY (SELECT * FROM {quoted}) TO '{out_path}' (FORMAT PARQUET)")
            else:
                conn.execute(f"COPY (SELECT * FROM {quoted}) TO '{out_path}' (HEADER, DELIMITER ',')")
        finally:
            conn.close()

        return self.store.register_transfer(
            artifact_path=out_path,
            producer_pipeline=producer_pipeline,
            table_name=table_name,
            row_count=row_count,
            schema_columns=schema_columns,
            consumer_pipelines=consumer_pipelines or [],
        )

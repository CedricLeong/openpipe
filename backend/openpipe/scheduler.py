"""Lightweight background scheduler for interval-based pipeline runs and auto-healing."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from openpipe.agent.maintainer import PipelineMaintainer
from openpipe.agent.runner import PipelineRunner
from openpipe.storage import OpenPipeStore


class PipelineScheduler:
    """Periodically checks pipelines with schedule_minutes > 0 and executes them."""

    def __init__(self, store: OpenPipeStore, runner: PipelineRunner, maintainer: PipelineMaintainer) -> None:
        self.store = store
        self.runner = runner
        self.maintainer = maintainer
        self._task: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._stop.clear()
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                settings = self.store.paths.load_settings()
                if settings.get("scheduler_enabled", True):
                    await self.tick()
            except Exception:
                pass
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=30.0)
            except asyncio.TimeoutError:
                continue

    async def tick(self) -> None:
        now = datetime.now(timezone.utc)
        for spec in self.store.list_pipelines():
            if spec.schedule_minutes <= 0 or spec.status in ("running", "healing"):
                continue
            due = True
            if spec.last_run_at:
                try:
                    last_dt = datetime.fromisoformat(spec.last_run_at)
                    due = now >= last_dt + timedelta(minutes=spec.schedule_minutes)
                except Exception:
                    due = True
            if due:
                run = await self.runner.run_pipeline(spec.id, trigger="scheduled")
                if run.status == "failed" and spec.auto_heal != "disabled":
                    await self.maintainer.heal_pipeline(spec.id)

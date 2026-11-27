"""OpenPipe CLI: manage local-first AI-maintained data pipelines from the terminal."""

from __future__ import annotations

import asyncio
from typing import Optional

import typer
import uvicorn
from rich.console import Console
from rich.table import Table

from openpipe.agent.maintainer import PipelineMaintainer
from openpipe.agent.runner import PipelineRunner
from openpipe.config import WorkspacePaths
from openpipe.models import CreatePipelineRequest
from openpipe.storage import OpenPipeStore

app = typer.Typer(
    name="openpipe",
    help="OpenPipe — Local-first AI workspace for autonomous data pipelines.",
    no_args_is_help=True,
)
console = Console()


def _services() -> tuple[OpenPipeStore, PipelineRunner, PipelineMaintainer]:
    store = OpenPipeStore(WorkspacePaths())
    runner = PipelineRunner(store)
    maintainer = PipelineMaintainer(store, runner)
    return store, runner, maintainer


@app.command()
def init(
    seed: bool = typer.Option(True, help="Create and run a sample Orders Revenue pipeline if workspace is empty."),
) -> None:
    """Initialize ~/OpenPipe local-first workspace."""
    store, runner, maintainer = _services()
    console.print(f"[bold green]Initialized OpenPipe workspace[/bold green] at [cyan]{store.paths.root}[/cyan]")
    if seed and not store.list_pipelines():
        console.print("Seeding starter pipeline: [bold]Ecommerce Orders Revenue[/bold]...")
        spec = asyncio.run(
            maintainer.create_pipeline(
                CreatePipelineRequest(
                    name="Ecommerce Orders Revenue",
                    prompt="Ingest e-commerce orders into DuckDB via dlt and compute daily revenue by region and channel summary.",
                )
            )
        )
        run = asyncio.run(runner.run_pipeline(spec.id, trigger="manual"))
        console.print(
            f"Created [cyan]{spec.id}[/cyan] -> run [bold]{run.status}[/bold] ({run.rows_loaded} rows loaded)"
        )


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", help="Host to bind the local OpenPipe API server."),
    port: int = typer.Option(8420, help="Port to bind the local OpenPipe API server."),
    reload: bool = typer.Option(False, help="Enable auto-reload for development."),
) -> None:
    """Start the local OpenPipe API & Web Workspace server."""
    console.print(f"[bold cyan]OpenPipe[/bold cyan] listening on http://{host}:{port}")
    uvicorn.run("openpipe.api.app:app", host=host, port=port, reload=reload)


@app.command()
def create(
    prompt: str = typer.Argument(..., help="Natural language description of the data pipeline to create."),
    name: Optional[str] = typer.Option(None, "--name", "-n", help="Optional pipeline name."),
    provider: str = typer.Option("auto", "--provider", "-p", help="Provider: auto, anthropic, openai, gemini, ollama, cli_claude, cli_codex, builtin."),
    run_now: bool = typer.Option(True, "--run/--no-run", help="Immediately execute the newly created pipeline."),
) -> None:
    """Create a new AI-maintained data pipeline from a prompt."""
    _, runner, maintainer = _services()
    spec = asyncio.run(
        maintainer.create_pipeline(CreatePipelineRequest(prompt=prompt, name=name, provider=provider))
    )
    console.print(f"[green]Created pipeline[/green] [bold]{spec.name}[/bold] ([cyan]{spec.id}[/cyan])")
    if run_now:
        run = asyncio.run(runner.run_pipeline(spec.id, trigger="manual"))
        console.print(f"Initial run [bold]{run.status}[/bold] in {run.duration_ms}ms — {run.rows_loaded} rows across {len(run.tables_snapshot)} tables.")


@app.command("list")
def list_pipelines() -> None:
    """List all persistent AI-maintained pipelines in the workspace."""
    store, _, _ = _services()
    pipelines = store.list_pipelines()
    if not pipelines:
        console.print("No pipelines yet. Run [bold]openpipe init[/bold] or [bold]openpipe create \"...\"[/bold].")
        return

    table = Table(title=f"OpenPipe Pipelines ({store.paths.root})")
    table.add_column("ID", style="cyan")
    table.add_column("Name", style="bold")
    table.add_column("Status")
    table.add_column("Provider")
    table.add_column("Rows", justify="right")
    table.add_column("Tables")
    for p in pipelines:
        color = {"healthy": "green", "failed": "red", "running": "yellow", "healing": "magenta"}.get(p.status, "white")
        table.add_row(p.id, p.name, f"[{color}]{p.status}[/{color}]", p.provider, str(p.row_count), ", ".join(p.tables))
    console.print(table)


@app.command()
def run(pipeline_id: str = typer.Argument(..., help="Pipeline ID to execute.")) -> None:
    """Run a pipeline's extract_load.py and transform.sql against DuckDB."""
    _, runner, _ = _services()
    rec = asyncio.run(runner.run_pipeline(pipeline_id, trigger="manual"))
    if rec.status == "success":
        console.print(f"[green]SUCCESS[/green] {rec.id} ({rec.duration_ms}ms) — {rec.rows_loaded} rows")
        for tbl, cols in rec.tables_snapshot.items():
            console.print(f"  • [cyan]{tbl}[/cyan] ({len(cols)} cols)")
    else:
        console.print(f"[red]FAILED[/red] {rec.id}: {rec.error_summary}")
        raise typer.Exit(code=1)


@app.command()
def heal(pipeline_id: str = typer.Argument(..., help="Pipeline ID to diagnose and self-heal.")) -> None:
    """Trigger the pipeline's AI maintainer to diagnose and repair its latest failure."""
    _, _, maintainer = _services()
    result = asyncio.run(maintainer.heal_pipeline(pipeline_id))
    console.print(f"Heal status: [bold]{result.get('status')}[/bold]")
    if result.get("diagnosis"):
        console.print(f"Diagnosis: {result['diagnosis']}")
    if result.get("summary"):
        console.print(f"Fix: {result['summary']}")


@app.command()
def status() -> None:
    """Show overall OpenPipe workspace status."""
    store, _, _ = _services()
    pipelines = store.list_pipelines()
    transfers = store.list_transfers()
    pending = store.list_approvals(status="pending")
    console.print(f"[bold]Workspace:[/bold] {store.paths.root}")
    console.print(f"[bold]Pipelines:[/bold] {len(pipelines)} total")
    console.print(f"[bold]Shared Transfers:[/bold] {len(transfers)} (SHA-256 verified)")
    console.print(f"[bold]Pending Approvals:[/bold] {len(pending)}")

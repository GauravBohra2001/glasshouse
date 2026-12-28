"""Typer entry point: python -m glasshouse run --data <folder>."""

from __future__ import annotations

import logging
import re
import secrets
from pathlib import Path
from typing import Annotated

import typer

from glasshouse import agent, config, inject, inject_report, pipeline, semantic
from glasshouse.db import connect
from glasshouse.guard import Guard
from glasshouse.rules import BY_ID

app = typer.Typer(add_completion=False, help="Glasshouse: a mini clinical data platform.")


@app.callback()
def main(verbose: Annotated[bool, typer.Option("--verbose", "-v", help="Log each stage.")] = False) -> None:
    logging.basicConfig(level=logging.INFO if verbose else logging.WARNING, format="%(levelname)s %(name)s: %(message)s")


@app.command()
def run(
    data: Annotated[Path, typer.Option("--data", help="Folder holding patients, conditions, medications, observations CSVs.")],
    db: Annotated[Path, typer.Option("--db", help="DuckDB file to write. Its tables are replaced.")] = config.DEFAULT_DB,
) -> None:
    """Run bronze, silver and gold on a data folder, then compute every cohort."""
    result = pipeline.run(data, db)
    typer.echo(f"batch {result.batch_id}  data {data}  db {db}\n")

    typer.echo("layers                          in          out   quarantined")
    for stage, table, rows_in, rows_out, q in result.layer_rows:
        typer.echo(f"  {stage:<7}{table:<22}{rows_in:>9,}  {rows_out:>11,}  {q:>12,}")

    typer.echo("\nrules")
    for rule_id, action, n in result.rule_counts:
        typer.echo(f"  {rule_id}  {action:<10} {n:>10,}  {BY_ID[rule_id].name}")

    for c in result.cohorts:
        typer.echo(f"\n{c.cohort_id} step counts")
        for i, s in enumerate(c.steps):
            typer.echo(f"  s{i}  {s.step:<45}{s.patients:>7,}")
        if c.secondary_entry_patients is not None:
            agree = "agrees" if c.secondary_entry_disagreements == 0 else f"{c.secondary_entry_disagreements} patients differ"
            typer.echo(f"  secondary entry match (description): {c.secondary_entry_patients:,} patients, {agree}")
        typer.echo(f"\n{c.cohort_id} sensitivity")
        for name, n in c.variants.items():
            typer.echo(f"  {name:<30}{n:>7,}")


@app.command()
def serve(port: Annotated[int, typer.Option("--port", help="Port on this machine.")] = 8000) -> None:
    """Serve the API and the page on http://127.0.0.1:PORT."""
    import uvicorn

    typer.echo(f"Serving the page and the API on http://127.0.0.1:{port}  (Ctrl+C to stop)")
    uvicorn.run("glasshouse.api:app", host="127.0.0.1", port=port, log_level="warning")


@app.command()
def ask(
    questions: Annotated[list[str], typer.Argument(help="One or more questions, answered in order in one session.")],
    session: Annotated[str | None, typer.Option("--session", help="Session ID, to keep the guard log across calls.")] = None,
    db: Annotated[Path, typer.Option("--db", help="DuckDB file written by run.")] = config.DEFAULT_DB,
) -> None:
    """Answer questions in English. Every number passes suppression and the differencing guard."""
    sem = semantic.load(pipeline.semantic_path(db))
    session_id = session or "s-" + secrets.token_hex(4)
    con = connect(db)
    try:
        guard = Guard(con, session_id)
        typer.echo(f"session {session_id}")
        for i, q in enumerate(questions, start=1):
            a = agent.answer(con, sem, q, guard)
            typer.echo(f"\nQ{i}  {q}")
            typer.echo(f"    {a.action}  run {a.run_id}")
            for line in a.text.splitlines():  # the guard's internal run reference is not for people
                typer.echo("    " + re.sub(r"\s*\[(r-\w+ step \d+|lineage step [^\]]+)\]", "", line))
            typer.echo(f"    source: {a.source} · {a.note}")
            if a.sanitized:
                typer.echo("    note: an instruction inside the question was ignored")
            if a.spec is not None:
                typer.echo(f"    spec: {a.spec.model_dump_json(exclude_defaults=True)}")
    finally:
        con.close()


@app.command("inject-bad-inputs")
def inject_bad_inputs(
    data: Annotated[Path, typer.Option("--data", help="The data folder to copy. It is only ever read.")],
    out: Annotated[Path, typer.Option("--out", help="New folder for the copy with injected rows. Must be empty.")],
    db: Annotated[Path, typer.Option("--db", help="DuckDB file for the injected run.")] = config.DEFAULT_DB.parent
    / "injected" / "glasshouse.duckdb",
) -> None:
    """P3-7: inject five bad inputs into a copy of the data, run the pipeline on it, and report each outcome."""
    result = inject.run(data, out, db)
    chain = inject_report.query_chain(db, result["codes"]["condition"])
    report = inject_report.render(result, chain)
    db.parent.joinpath("injection_report.md").write_text(report + "\n")
    typer.echo(f"copy with injected rows: {out}\ndb: {db}\nreport: {db.parent / 'injection_report.md'}\n")
    typer.echo(report)

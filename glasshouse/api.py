"""FastAPI routes, and the page. Every answer carries its run_id; /trace and /lineage expand that run."""

from __future__ import annotations

import os
import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Literal

import duckdb
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from glasshouse import agent, catalog, config, lineage, pipeline, semantic, trace
from glasshouse.db import connect
from glasshouse.guard import Guard

app = FastAPI(title="Glasshouse", version="0.4.0")
PAGE = config.REPO_ROOT / "web" / "index.html"
NO_RUN = "There's no pipeline run to read yet, so nothing was counted. Run: python -m glasshouse run --data <folder>"
BUSY = "The database is in use by another process, probably a pipeline run. Nothing was counted. Try again when it finishes."


class AskRequest(BaseModel):
    question: str
    session_id: str | None = None  # reuse it to keep the differencing guard's memory across questions


def _db() -> Path:
    return Path(os.environ.get("GLASSHOUSE_DB", str(config.DEFAULT_DB)))


@contextmanager
def _open() -> Iterator[tuple[duckdb.DuckDBPyConnection, dict[str, Any]]]:
    """The database and its semantic layer. A missing run is a 503: connecting would create an empty file."""
    db = _db()
    if not db.is_file() or not pipeline.semantic_path(db).is_file():
        raise HTTPException(status_code=503, detail=NO_RUN)
    try:
        con = connect(db)
    except duckdb.IOException as e:
        raise HTTPException(status_code=503, detail=BUSY) from e
    try:
        yield con, semantic.load(pipeline.semantic_path(db))
    finally:
        con.close()


@app.get("/", include_in_schema=False)
def page() -> FileResponse:
    return FileResponse(PAGE, media_type="text/html", headers={"Cache-Control": "no-cache"})


@app.post("/ask")
def ask(req: AskRequest) -> agent.AgentAnswer:
    with _open() as (con, sem):
        return agent.answer(con, sem, req.question, Guard(con, req.session_id or "s-" + secrets.token_hex(4)))


@app.get("/suggestions")
def get_suggestions() -> list[dict[str, str]]:
    return catalog.suggestions()


@app.get("/trace/{run_id}")
def get_trace(run_id: str) -> list[dict[str, Any]]:
    with _open() as (con, _):
        rows = trace.fetch(con, run_id)
    if not rows:
        raise HTTPException(status_code=404, detail=f"No trace for run {run_id}. Run IDs come from POST /ask.")
    return rows


@app.get("/lineage/{run_id}")
def get_lineage(run_id: str) -> lineage.Lineage:
    with _open() as (con, sem):
        try:
            return lineage.expand(con, sem, run_id)
        except lineage.NoLineage as e:
            raise HTTPException(status_code=404, detail=str(e)) from e


@app.get("/run")
def get_run() -> dict[str, Any]:
    with _open() as (con, _):
        return catalog.run_summary(con)


@app.get("/rules/{rule_id}/rows")
def get_rule_rows(rule_id: str, action: Literal["quarantine", "repair", "flag"] = "quarantine") -> dict[str, Any]:
    with _open() as (con, _):
        try:
            return catalog.rule_rows(con, rule_id, action)
        except LookupError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e


@app.get("/catalog")
def get_catalog() -> dict[str, Any]:
    with _open() as (_, sem):
        return catalog.catalog(sem)

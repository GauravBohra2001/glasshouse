"""FastAPI routes, and the page. Every answer carries its run_id; /trace and /lineage expand that run."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import Any, Literal

import duckdb
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel
from starlette.background import BackgroundTask

from glasshouse import agent, attack, catalog, config, lineage, pipeline, semantic, sessions, trace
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


def _session(request: Request, response: Response) -> str:
    """The browser's session from its cookie, or a new one. Refreshing the cookie keeps it alive while in use."""
    sid = request.cookies.get(sessions.COOKIE) or sessions.new_id()
    response.set_cookie(sessions.COOKIE, sid, max_age=sessions.MAX_AGE_S, httponly=True, samesite="lax")
    return sid


@app.post("/ask")
def ask(req: AskRequest, request: Request, response: Response) -> agent.AgentAnswer:
    """An explicit session_id is for scripts. A browser sends none and is held to its cookie's session."""
    sid = req.session_id or _session(request, response)
    with _open() as (con, sem):
        answer = agent.answer(con, sem, req.question, Guard(con, sid))
        sessions.save(con, sid, answer)
    return answer


@app.get("/session")
def get_session(request: Request) -> list[dict[str, Any]]:
    """The questions asked in this browser's session and what each was shown, oldest first."""
    sid = request.cookies.get(sessions.COOKIE)
    if not sid:
        return []
    with _open() as (con, _):
        return sessions.thread(con, sid)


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


@app.post("/attack")
def run_attack() -> StreamingResponse:
    """Try to break it: the fixed attack in two sessions of its own, one NDJSON line per step as each finishes.

    It reads no cookie and sets none, so the caller's session is neither used nor changed. The database is opened
    before the stream starts, so a missing run is still a 503 and a release without the needed groups is a 409.
    """
    stack = ExitStack()
    con, sem = stack.enter_context(_open())
    try:
        p = attack.plan(con, sem)
    except attack.NoAttack as e:
        stack.close()
        raise HTTPException(status_code=409, detail=str(e)) from e

    def lines() -> Iterator[str]:
        with stack:
            for step in attack.paced(attack.run(con, sem, p), attack.PACE_S):
                yield step.model_dump_json() + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson", background=BackgroundTask(stack.close))

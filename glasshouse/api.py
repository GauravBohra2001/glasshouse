"""FastAPI routes. Every answer carries its run_id; GET /trace/{run_id} returns that run's execution record."""

from __future__ import annotations

import os
import secrets
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from glasshouse import agent, config, pipeline, semantic, trace
from glasshouse.db import connect
from glasshouse.guard import Guard

app = FastAPI(title="Glasshouse", version="0.3.0")


class AskRequest(BaseModel):
    question: str
    session_id: str | None = None  # reuse it to keep the differencing guard's memory across questions


def _db() -> Path:
    return Path(os.environ.get("GLASSHOUSE_DB", str(config.DEFAULT_DB)))


@app.post("/ask")
def ask(req: AskRequest) -> agent.AgentAnswer:
    db = _db()
    sem = semantic.load(pipeline.semantic_path(db))
    con = connect(db)
    try:
        return agent.answer(con, sem, req.question, Guard(con, req.session_id or "s-" + secrets.token_hex(4)))
    finally:
        con.close()


@app.get("/trace/{run_id}")
def get_trace(run_id: str) -> list[dict[str, Any]]:
    con = connect(_db())
    try:
        rows = trace.fetch(con, run_id)
    finally:
        con.close()
    if not rows:
        raise HTTPException(status_code=404, detail=f"No trace for run {run_id}. Run IDs come from POST /ask.")
    return rows

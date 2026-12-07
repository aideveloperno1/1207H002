"""Opt-in recommendation traces containing operational metadata only."""

import asyncio
import logging
import os
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from functools import lru_cache
from uuid import uuid4

log = logging.getLogger(__name__)
active_trace = ContextVar("recommendation_trace", default=None)


def enabled():
    return (
        os.getenv("SERVICE03_TRACE_RECOMMENDATIONS") == "1"
        and os.getenv("VERCEL_ENV") != "production"
        and bool(os.getenv("LANGSMITH_API_KEY", "").strip())
    )


def new_run(name, parent=None):
    start = datetime.now(timezone.utc)
    run_id = uuid4()
    order = f"{start:%Y%m%dT%H%M%S%fZ}{run_id}"
    return {
        "id": run_id,
        "name": name,
        "run_type": "chain",
        "session_name": os.getenv("LANGSMITH_PROJECT") or "1207H002-recommendation-preview",
        "start_time": start,
        "trace_id": parent["id"] if parent else run_id,
        "dotted_order": f"{parent['dotted_order']}.{order}" if parent else order,
        "parent_run_id": parent["id"] if parent else None,
        "inputs": {},
        "outputs": {},
    }


@contextmanager
def stage(name):
    runs = active_trace.get()
    if runs is None:
        yield {}
        return
    run = new_run(name, runs[0])
    runs.append(run)
    try:
        yield run["outputs"]
    except BaseException:
        run["error"] = "Stage did not complete"
        raise
    finally:
        run["end_time"] = datetime.now(timezone.utc)


def selected(posting_id):
    runs = active_trace.get()
    if runs is not None:
        runs[0]["outputs"]["selected_posting_id"] = posting_id


@lru_cache(maxsize=1)
def trace_client():
    from langsmith import Client

    return Client(timeout_ms=2500, auto_batch_tracing=False)


def send(runs):
    trace_client().batch_ingest_runs(create=runs)


async def capture(work):
    if not enabled():
        return await work

    root = new_run("Job recommendation")
    runs = [root]
    token = active_trace.set(runs)
    try:
        result = await work
        root["outputs"]["status"] = result.get("status", "unknown") if result else "stopped"
        if root["outputs"]["status"] == "failed":
            root["error"] = "Recommendation failed"
        return result
    finally:
        root["end_time"] = datetime.now(timezone.utc)
        active_trace.reset(token)
        try:
            await asyncio.wait_for(asyncio.to_thread(send, runs), timeout=8)
        except Exception:
            log.warning("Recommendation trace could not be delivered")

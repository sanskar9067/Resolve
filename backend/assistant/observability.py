"""Opt-in, metadata-only LangSmith traces. Never serialize the graph state."""

import asyncio
import logging
import os
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache, wraps

from langsmith import Client, tracing_context
from langsmith.run_trees import RunTree

log = logging.getLogger(__name__)
_current = ContextVar("resolve_run", default=None)


def settings():
    enabled = os.getenv("LANGSMITH_TRACING", "").strip().lower() == "true"
    configured = bool(os.getenv("LANGSMITH_API_KEY", "").strip())
    return {
        "status": "disabled"
        if not enabled
        else ("enabled" if configured else "missing key"),
        "project": os.getenv("LANGSMITH_PROJECT", "").strip() or "resolve-ai",
    }


@lru_cache(maxsize=1)
def client():
    # Construct lazily in the Celery child or API replica, never before fork.
    return Client(
        timeout_ms=3000, auto_batch_tracing=True, omit_traced_runtime_info=True
    )


def flush():
    if client.cache_info().currsize:
        try:
            client().flush(timeout=2)
        except Exception:
            log.warning("Could not flush LangSmith traces")


@contextmanager
def _span(name, kind="chain", *, root=None, metadata=None, inputs=None):
    parent = _current.get()
    run = None
    if root or parent is not None:
        try:
            args = dict(
                name=name,
                run_type=kind,
                inputs=inputs or {},
                extra={"metadata": metadata or {}},
            )
            if root:
                run = RunTree(
                    **args, project_name=root, ls_client=client(), tags=["resolve"]
                )
            else:
                run = parent.create_child(**args)
        except Exception as exc:
            log.warning("LangSmith span unavailable (%s)", type(exc).__name__)
    token = _current.set(run)
    outputs = {}
    error = None
    try:
        yield outputs
    except BaseException as exc:
        # SDK/provider exceptions can include the entire request. Keep only the type.
        error = (
            "Cancelled"
            if isinstance(exc, asyncio.CancelledError)
            else type(exc).__name__
        )
        raise
    finally:
        _current.reset(token)
        if run is not None:
            try:
                run.end(outputs=outputs, error=error)
                if root:
                    run.post(exclude_child_runs=False)
            except Exception as exc:
                log.warning("LangSmith export unavailable (%s)", type(exc).__name__)


@contextmanager
def trace_job(job, state, attempt=1, cached=False):
    config = settings()
    # Disable automatic callbacks even when the SDK environment flag is true.
    # Otherwise LangGraph records full files, messages and model prompts.
    with tracing_context(enabled=False, parent=False):
        if config["status"] != "enabled":
            yield {}
            return
        with _span(
            "Resolve cache hit" if cached else "Resolve agent",
            root=config["project"],
            metadata={"job_id": job, "attempt": attempt, "cache_hit": cached},
            inputs={
                "has_incident": bool(state.get("incident")),
                "message_count": len(state.get("messages", [])),
                "attachment_count": len(state.get("attachments", [])),
                "history_count": len(state.get("history", [])),
                "draft_count": len(state.get("drafts", {})),
            },
        ) as summary:
            yield summary


def summarize(result):
    mode = result.get("mode")
    proposal = (result.get("proposal") or {}).get("kind")
    return {
        "route": mode if mode in ("analysis", "code", "clarify") else "unknown",
        "proposal": proposal if proposal in ("diff", "snippet") else "none",
        "plan_steps": len(result.get("plan", [])),
        "sources": len(result.get("source", {}).get("excerpts", [])),
    }


def node(name, function):
    @wraps(function)
    async def wrapped(state):
        with _span(name, "retriever" if name == "search" else "chain") as outputs:
            result = await function(state)
            if name in ("search", "read"):
                outputs["sources"] = len(result["source"]["excerpts"])
            elif name == "analyze_and_plan":
                outputs.update(summarize(result))
            else:
                outputs["proposal"] = summarize(result)["proposal"]
            return result

    return wrapped


@contextmanager
def model_call(model, purpose):
    with _span(
        "Claude · " + purpose,
        "llm",
        metadata={"ls_provider": "anthropic", "ls_model_name": model},
    ) as out:
        yield out


def token_counts(message):
    usage = getattr(message, "usage_metadata", None) or {}
    return {
        k: usage[k]
        for k in ("input_tokens", "output_tokens", "total_tokens")
        if isinstance(usage.get(k), int)
    }

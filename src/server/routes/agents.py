"""
Agent execution API routes.

Provides endpoints for running agents (sync and async), polling status,
retrieving execution history, and managing agent configurations.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query
from pydantic import BaseModel, Field

from ..schemas.requests import (
    AgentConfigCreateRequest,
    AgentConfigUpdateRequest,
    AgentRunRequest,
)
from ..schemas.responses import (
    AgentRunResponse,
    AgentStatusResponse,
    PaginatedResponse,
    StatusResponse,
)

logger = logging.getLogger(__name__)
router = APIRouter()


# ---------------------------------------------------------------------------
# In-memory stores
# ---------------------------------------------------------------------------

class AgentState(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


_agent_runs: dict[str, dict[str, Any]] = {}
_agent_configs: dict[str, dict[str, Any]] = {}
_agent_history: list[dict[str, Any]] = []


# ---------------------------------------------------------------------------
# Background execution helpers
# ---------------------------------------------------------------------------

async def _execute_agent(run_id: str, config: dict[str, Any]) -> None:
    """Simulate agent execution in the background.

    In production this would dispatch to the actual agent runtime.
    """
    run = _agent_runs.get(run_id)
    if not run:
        return

    run["status"] = AgentState.RUNNING.value
    run["started_at"] = datetime.now(timezone.utc).isoformat()
    logger.info("Agent run %s started (agent=%s)", run_id, config.get("agent_type"))

    try:
        # Simulate work with configurable delay
        delay = config.get("execution_time_seconds", 1.0)
        await asyncio.sleep(min(delay, 30))

        run["status"] = AgentState.COMPLETED.value
        run["completed_at"] = datetime.now(timezone.utc).isoformat()
        run["result"] = {
            "output": f"Agent {config.get('agent_type', 'unknown')} completed successfully",
            "metrics": {"tokens_used": 1024, "latency_ms": int(delay * 1000)},
        }

        _agent_history.append(
            {
                "run_id": run_id,
                "agent_type": config.get("agent_type"),
                "status": AgentState.COMPLETED.value,
                "started_at": run["started_at"],
                "completed_at": run["completed_at"],
                "config_id": run.get("config_id"),
            }
        )
        logger.info("Agent run %s completed", run_id)

    except asyncio.CancelledError:
        run["status"] = AgentState.CANCELLED.value
        run["completed_at"] = datetime.now(timezone.utc).isoformat()
        logger.warning("Agent run %s cancelled", run_id)

    except Exception:
        run["status"] = AgentState.FAILED.value
        run["completed_at"] = datetime.now(timezone.utc).isoformat()
        run["error"] = "Internal execution error"
        logger.exception("Agent run %s failed", run_id)

        _agent_history.append(
            {
                "run_id": run_id,
                "agent_type": config.get("agent_type"),
                "status": AgentState.FAILED.value,
                "started_at": run.get("started_at"),
                "completed_at": run["completed_at"],
                "error": run.get("error"),
            }
        )


# ---------------------------------------------------------------------------
# Agent Run Endpoints
# ---------------------------------------------------------------------------

@router.post(
    "/run",
    response_model=AgentRunResponse,
    status_code=202,
    summary="Start an agent run (async)",
)
async def run_agent_async(
    body: AgentRunRequest, background_tasks: BackgroundTasks
) -> AgentRunResponse:
    """Start an agent execution asynchronously.

    Returns a run ID that can be used to poll status or retrieve results.
    The actual execution happens in a background task.
    """
    run_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()

    config = body.model_dump()
    config["execution_time_seconds"] = config.get("execution_time_seconds", 2.0)

    run = {
        "id": run_id,
        "status": AgentState.PENDING.value,
        "agent_type": body.agent_type,
        "input": body.input,
        "parameters": body.parameters or {},
        "config_id": body.config_id,
        "created_at": now,
        "started_at": None,
        "completed_at": None,
        "result": None,
        "error": None,
    }

    _agent_runs[run_id] = run
    background_tasks.add_task(_execute_agent, run_id, config)

    logger.info("Queued agent run %s (type=%s)", run_id, body.agent_type)
    return AgentRunResponse(
        run_id=run_id,
        status=AgentState.PENDING.value,
        agent_type=body.agent_type,
        created_at=now,
        status_url=f"/api/v1/agents/runs/{run_id}/status",
    )


@router.post(
    "/run-sync",
    response_model=dict[str, Any],
    summary="Run an agent synchronously",
)
async def run_agent_sync(body: AgentRunRequest) -> dict[str, Any]:
    """Execute an agent and wait for the result.

    Blocks until the agent completes or times out (default 30s).
    Use the async endpoint for long-running agents.
    """
    run_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()

    run = {
        "id": run_id,
        "status": AgentState.PENDING.value,
        "agent_type": body.agent_type,
        "input": body.input,
        "parameters": body.parameters or {},
        "config_id": body.config_id,
        "created_at": now,
        "started_at": now,
        "completed_at": None,
        "result": None,
        "error": None,
    }
    _agent_runs[run_id] = run

    config = body.model_dump()
    config["execution_time_seconds"] = config.get("execution_time_seconds", 2.0)

    # Execute inline with a timeout
    try:
        await asyncio.wait_for(
            _execute_agent(run_id, config),
            timeout=body.timeout_seconds or 30,
        )
    except asyncio.TimeoutError:
        run["status"] = AgentState.FAILED.value
        run["error"] = "Execution timed out"
        run["completed_at"] = datetime.now(timezone.utc).isoformat()
        logger.warning("Agent run %s timed out", run_id)

    return _agent_runs[run_id]


# ---------------------------------------------------------------------------
# Run Status & Results
# ---------------------------------------------------------------------------

@router.get(
    "/runs/{run_id}/status",
    response_model=AgentStatusResponse,
    summary="Get agent run status",
)
async def get_agent_status(run_id: str) -> AgentStatusResponse:
    """Poll the status and result of an agent run."""
    run = _agent_runs.get(run_id)
    if not run:
        raise HTTPException(status_code=404, detail=f"Run {run_id} not found")

    return AgentStatusResponse(
        run_id=run["id"],
        status=run["status"],
        agent_type=run["agent_type"],
        created_at=run["created_at"],
        started_at=run.get("started_at"),
        completed_at=run.get("completed_at"),
        result=run.get("result"),
        error=run.get("error"),
    )


@router.post(
    "/runs/{run_id}/cancel",
    response_model=StatusResponse,
    summary="Cancel a running agent",
)
async def cancel_agent_run(run_id: str) -> StatusResponse:
    """Request cancellation of an in-progress agent run."""
    run = _agent_runs.get(run_id)
    if not run:
        raise HTTPException(status_code=404, detail=f"Run {run_id} not found")

    if run["status"] not in (AgentState.PENDING.value, AgentState.RUNNING.value):
        raise HTTPException(
            status_code=409,
            detail=f"Run is already {run['status']}, cannot cancel",
        )

    run["status"] = AgentState.CANCELLED.value
    run["completed_at"] = datetime.now(timezone.utc).isoformat()
    logger.info("Agent run %s cancelled by user request", run_id)
    return StatusResponse(status="ok", message=f"Run {run_id} cancelled")


# ---------------------------------------------------------------------------
# Run History
# ---------------------------------------------------------------------------

@router.get(
    "/runs",
    response_model=PaginatedResponse,
    summary="List agent run history",
)
async def list_agent_runs(
    agent_type: str | None = Query(None),
    status: str | None = Query(None),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> PaginatedResponse:
    """List agent execution history with optional filtering."""
    items = list(_agent_runs.values())

    if agent_type:
        items = [r for r in items if r.get("agent_type") == agent_type]
    if status:
        items = [r for r in items if r.get("status") == status]

    items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
    total = len(items)
    page = items[offset: offset + limit]

    return PaginatedResponse(
        items=page,
        total=total,
        limit=limit,
        offset=offset,
        has_more=(offset + limit) < total,
    )


@router.get(
    "/runs/{run_id}/result",
    response_model=dict[str, Any],
    summary="Get agent run result",
)
async def get_agent_result(run_id: str) -> dict[str, Any]:
    """Retrieve the full result of a completed agent run."""
    run = _agent_runs.get(run_id)
    if not run:
        raise HTTPException(status_code=404, detail=f"Run {run_id} not found")

    if run["status"] == AgentState.PENDING.value:
        raise HTTPException(status_code=409, detail="Run is still pending")
    if run["status"] == AgentState.RUNNING.value:
        raise HTTPException(status_code=409, detail="Run is still in progress")
    if run["status"] == AgentState.FAILED.value:
        raise HTTPException(status_code=422, detail=f"Run failed: {run.get('error')}")
    if run["status"] == AgentState.CANCELLED.value:
        raise HTTPException(status_code=410, detail="Run was cancelled")

    return run.get("result", {})


@router.get(
    "/history",
    response_model=list[dict[str, Any]],
    summary="Get compact agent history",
)
async def get_compact_history(
    limit: int = Query(50, ge=1, le=200),
) -> list[dict[str, Any]]:
    """Return compact execution history (most recent first)."""
    sorted_history = sorted(
        _agent_history, key=lambda x: x.get("completed_at", ""), reverse=True
    )
    return sorted_history[:limit]


# ---------------------------------------------------------------------------
# Agent Configuration CRUD
# ---------------------------------------------------------------------------

@router.post(
    "/configs",
    response_model=dict[str, Any],
    status_code=201,
    summary="Create agent configuration",
)
async def create_agent_config(body: AgentConfigCreateRequest) -> dict[str, Any]:
    """Create a reusable agent configuration."""
    config_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()

    config = {
        "id": config_id,
        "name": body.name,
        "agent_type": body.agent_type,
        "description": body.description or "",
        "parameters": body.parameters or {},
        "max_retries": body.max_retries or 3,
        "timeout_seconds": body.timeout_seconds or 60,
        "created_at": now,
        "updated_at": now,
        "created_by": body.created_by or "anonymous",
        "is_active": True,
    }

    _agent_configs[config_id] = config
    logger.info("Created agent config %s (type=%s)", config_id, body.agent_type)
    return config


@router.get(
    "/configs",
    response_model=PaginatedResponse,
    summary="List agent configurations",
)
async def list_agent_configs(
    agent_type: str | None = Query(None),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> PaginatedResponse:
    """List agent configurations with optional type filter."""
    items = list(_agent_configs.values())
    if agent_type:
        items = [c for c in items if c.get("agent_type") == agent_type]

    items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
    total = len(items)
    page = items[offset: offset + limit]

    return PaginatedResponse(
        items=page,
        total=total,
        limit=limit,
        offset=offset,
        has_more=(offset + limit) < total,
    )


@router.get(
    "/configs/{config_id}",
    response_model=dict[str, Any],
    summary="Get agent configuration",
)
async def get_agent_config(config_id: str) -> dict[str, Any]:
    """Retrieve a specific agent configuration."""
    config = _agent_configs.get(config_id)
    if not config:
        raise HTTPException(status_code=404, detail=f"Config {config_id} not found")
    return config


@router.put(
    "/configs/{config_id}",
    response_model=dict[str, Any],
    summary="Update agent configuration",
)
async def update_agent_config(
    config_id: str, body: AgentConfigUpdateRequest
) -> dict[str, Any]:
    """Update an existing agent configuration."""
    config = _agent_configs.get(config_id)
    if not config:
        raise HTTPException(status_code=404, detail=f"Config {config_id} not found")

    update_data = body.model_dump(exclude_unset=True)
    config.update(update_data)
    config["updated_at"] = datetime.now(timezone.utc).isoformat()

    logger.info("Updated agent config %s", config_id)
    return config


@router.delete(
    "/configs/{config_id}",
    response_model=StatusResponse,
    summary="Delete agent configuration",
)
async def delete_agent_config(config_id: str) -> StatusResponse:
    """Soft-delete an agent configuration."""
    config = _agent_configs.get(config_id)
    if not config:
        raise HTTPException(status_code=404, detail=f"Config {config_id} not found")

    config["is_active"] = False
    config["updated_at"] = datetime.now(timezone.utc).isoformat()
    logger.info("Soft-deleted agent config %s", config_id)
    return StatusResponse(status="ok", message=f"Config {config_id} deactivated")


# ---------------------------------------------------------------------------
# Agent Types
# ---------------------------------------------------------------------------

@router.get(
    "/types",
    response_model=list[dict[str, Any]],
    summary="List available agent types",
)
async def list_agent_types() -> list[dict[str, Any]]:
    """Return metadata about all registered agent types."""
    return [
        {
            "type": "planner",
            "description": "Decomposes tasks into actionable steps",
            "supported_parameters": ["max_steps", "strategy"],
        },
        {
            "type": "executor",
            "description": "Executes individual steps with tool access",
            "supported_parameters": ["tools", "timeout"],
        },
        {
            "type": "reviewer",
            "description": "Reviews outputs for quality and correctness",
            "supported_parameters": ["criteria", "strictness"],
        },
        {
            "type": "critic",
            "description": "Provides constructive feedback on agent outputs",
            "supported_parameters": ["focus_areas", "severity_threshold"],
        },
        {
            "type": "orchestrator",
            "description": "Coordinates multi-agent workflows",
            "supported_parameters": ["concurrency", "strategy", "fallback"],
        },
    ]


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------

@router.get(
    "/metrics",
    response_model=dict[str, Any],
    summary="Agent execution metrics",
)
async def agent_metrics() -> dict[str, Any]:
    """Return aggregate execution metrics."""
    runs = list(_agent_runs.values())
    total = len(runs)
    by_status: dict[str, int] = {}
    by_type: dict[str, int] = {}

    for r in runs:
        s = r.get("status", "unknown")
        by_status[s] = by_status.get(s, 0) + 1
        t = r.get("agent_type", "unknown")
        by_type[t] = by_type.get(t, 0) + 1

    completed_runs = [r for r in runs if r.get("completed_at") and r.get("started_at")]
    avg_latency_ms = 0.0
    if completed_runs:
        latencies = []
        for r in completed_runs:
            try:
                start = datetime.fromisoformat(r["started_at"])
                end = datetime.fromisoformat(r["completed_at"])
                latencies.append((end - start).total_seconds() * 1000)
            except (ValueError, TypeError):
                pass
        if latencies:
            avg_latency_ms = sum(latencies) / len(latencies)

    return {
        "total_runs": total,
        "by_status": by_status,
        "by_type": by_type,
        "avg_latency_ms": round(avg_latency_ms, 2),
        "active_configs": sum(1 for c in _agent_configs.values() if c.get("is_active")),
    }

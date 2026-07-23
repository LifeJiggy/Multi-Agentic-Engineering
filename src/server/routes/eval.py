"""
Evaluation API routes.

Provides endpoints for running evaluations, retrieving results,
comparing evaluation runs, and managing evaluation configurations.
"""

from __future__ import annotations

import asyncio
import logging
import math
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query
from pydantic import BaseModel, Field

from ..schemas.requests import (
    EvalConfigCreateRequest,
    EvalRunRequest,
)
from ..schemas.responses import (
    EvalConfigResponse,
    EvalCompareResponse,
    EvalResultResponse,
    EvalRunResponse,
    PaginatedResponse,
    StatusResponse,
)

logger = logging.getLogger(__name__)
router = APIRouter()


# ---------------------------------------------------------------------------
# In-memory stores
# ---------------------------------------------------------------------------

_eval_runs: dict[str, dict[str, Any]] = {}
_eval_results: dict[str, dict[str, Any]] = {}
_eval_configs: dict[str, dict[str, Any]] = {}


# ---------------------------------------------------------------------------
# Evaluation metric helpers
# ---------------------------------------------------------------------------

def _compute_accuracy(predictions: list[str], references: list[str]) -> float:
    """Compute exact-match accuracy between predictions and references."""
    if not predictions or not references:
        return 0.0
    matches = sum(1 for p, r in zip(predictions, references) if p.strip() == r.strip())
    return matches / len(references)


def _compute_f1(prediction: str, reference: str) -> float:
    """Compute token-level F1 between prediction and reference."""
    pred_tokens = set(prediction.lower().split())
    ref_tokens = set(reference.lower().split())

    if not pred_tokens or not ref_tokens:
        return 0.0

    common = pred_tokens & ref_tokens
    if not common:
        return 0.0

    precision = len(common) / len(pred_tokens)
    recall = len(common) / len(ref_tokens)
    f1 = 2 * precision * recall / (precision + recall)
    return f1


def _compute_bleu_like(prediction: str, reference: str) -> float:
    """Simplified BLEU-like score based on n-gram overlap."""
    pred_tokens = prediction.lower().split()
    ref_tokens = reference.lower().split()

    if not pred_tokens:
        return 0.0

    # Unigram precision
    ref_counter = {}
    for t in ref_tokens:
        ref_counter[t] = ref_counter.get(t, 0) + 1

    clipped = 0
    for t in pred_tokens:
        if ref_counter.get(t, 0) > 0:
            clipped += 1
            ref_counter[t] -= 1

    return clipped / len(pred_tokens) if pred_tokens else 0.0


def _aggregate_metrics(
    predictions: list[str],
    references: list[str],
    metric_fn: Any | None = None,
) -> dict[str, Any]:
    """Compute a set of evaluation metrics."""
    accuracy = _compute_accuracy(predictions, references)

    f1_scores = [_compute_f1(p, r) for p, r in zip(predictions, references)]
    avg_f1 = sum(f1_scores) / len(f1_scores) if f1_scores else 0.0

    bleu_scores = [_compute_bleu_like(p, r) for p, r in zip(predictions, references)]
    avg_bleu = sum(bleu_scores) / len(bleu_scores) if bleu_scores else 0.0

    # Statistical measures
    n = len(f1_scores)
    variance = (
        sum((x - avg_f1) ** 2 for x in f1_scores) / n if n > 1 else 0.0
    )
    std_dev = math.sqrt(variance)

    return {
        "accuracy": round(accuracy, 4),
        "f1": round(avg_f1, 4),
        "bleu": round(avg_bleu, 4),
        "f1_min": round(min(f1_scores), 4) if f1_scores else 0.0,
        "f1_max": round(max(f1_scores), 4) if f1_scores else 0.0,
        "f1_std": round(std_dev, 4),
        "sample_count": n,
    }


# ---------------------------------------------------------------------------
# Background evaluation execution
# ---------------------------------------------------------------------------

async def _run_evaluation(run_id: str, config: dict[str, Any]) -> None:
    """Execute an evaluation run in the background."""
    run = _eval_runs.get(run_id)
    if not run:
        return

    run["status"] = "running"
    run["started_at"] = datetime.now(timezone.utc).isoformat()
    logger.info("Eval run %s started (config=%s)", run_id, config.get("name"))

    try:
        # Simulate evaluation work
        await asyncio.sleep(0.5)

        # Generate simulated results
        test_cases = config.get("test_cases", [])
        predictions = [f"simulated_output_{i}" for i in range(len(test_cases))]
        references = [tc.get("expected", f"expected_{i}") for i, tc in enumerate(test_cases)]

        metrics = _aggregate_metrics(predictions, references)

        result = {
            "run_id": run_id,
            "metrics": metrics,
            "predictions": predictions,
            "references": references,
            "test_case_results": [
                {
                    "index": i,
                    "input": tc.get("input", ""),
                    "expected": tc.get("expected", ""),
                    "predicted": predictions[i],
                    "correct": predictions[i].strip() == references[i].strip(),
                }
                for i, tc in enumerate(test_cases)
            ],
        }

        _eval_results[run_id] = result
        run["status"] = "completed"
        run["completed_at"] = datetime.now(timezone.utc).isoformat()
        run["metrics"] = metrics

        logger.info(
            "Eval run %s completed (accuracy=%.2f, f1=%.4f)",
            run_id,
            metrics["accuracy"],
            metrics["f1"],
        )

    except Exception as e:
        run["status"] = "failed"
        run["completed_at"] = datetime.now(timezone.utc).isoformat()
        run["error"] = str(e)
        logger.exception("Eval run %s failed", run_id)


# ---------------------------------------------------------------------------
# Evaluation Run Endpoints
# ---------------------------------------------------------------------------

@router.post(
    "",
    response_model=EvalRunResponse,
    status_code=202,
    summary="Start an evaluation run",
)
async def start_eval_run(
    body: EvalRunRequest, background_tasks: BackgroundTasks
) -> EvalRunResponse:
    """Start an evaluation run against a prompt or agent configuration.

    Evaluates the target against provided test cases and returns
    accuracy, F1, and BLEU-like metrics.
    """
    run_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()

    run = {
        "id": run_id,
        "name": body.name or f"eval_{run_id[:8]}",
        "target_type": body.target_type,
        "target_id": body.target_id,
        "config_id": body.config_id,
        "status": "pending",
        "test_case_count": len(body.test_cases or []),
        "created_at": now,
        "started_at": None,
        "completed_at": None,
        "metrics": None,
        "error": None,
    }

    _eval_runs[run_id] = run

    eval_config = {
        "name": run["name"],
        "test_cases": body.test_cases or [],
        "parameters": body.parameters or {},
    }
    background_tasks.add_task(_run_evaluation, run_id, eval_config)

    logger.info(
        "Queued eval run %s (target=%s:%s)",
        run_id, body.target_type, body.target_id,
    )
    return EvalRunResponse(
        run_id=run_id,
        status="pending",
        name=run["name"],
        created_at=now,
        status_url=f"/api/v1/evals/{run_id}/status",
    )


@router.get(
    "",
    response_model=PaginatedResponse,
    summary="List evaluation runs",
)
async def list_eval_runs(
    target_type: str | None = Query(None),
    target_id: str | None = Query(None),
    status: str | None = Query(None),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> PaginatedResponse:
    """List evaluation runs with optional filtering."""
    items = list(_eval_runs.values())

    if target_type:
        items = [r for r in items if r.get("target_type") == target_type]
    if target_id:
        items = [r for r in items if r.get("target_id") == target_id]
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
    "/{run_id}",
    response_model=EvalResultResponse,
    summary="Get evaluation run details",
)
async def get_eval_run(run_id: str) -> EvalResultResponse:
    """Retrieve the status and summary of an evaluation run."""
    run = _eval_runs.get(run_id)
    if not run:
        raise HTTPException(status_code=404, detail=f"Eval run {run_id} not found")

    return EvalResultResponse(
        run_id=run["id"],
        name=run.get("name"),
        target_type=run["target_type"],
        target_id=run["target_id"],
        status=run["status"],
        created_at=run["created_at"],
        started_at=run.get("started_at"),
        completed_at=run.get("completed_at"),
        metrics=run.get("metrics"),
        error=run.get("error"),
    )


@router.get(
    "/{run_id}/results",
    response_model=dict[str, Any],
    summary="Get full evaluation results",
)
async def get_eval_results(run_id: str) -> dict[str, Any]:
    """Retrieve the full results including per-test-case breakdown."""
    run = _eval_runs.get(run_id)
    if not run:
        raise HTTPException(status_code=404, detail=f"Eval run {run_id} not found")

    if run["status"] != "completed":
        raise HTTPException(status_code=409, detail=f"Eval run is {run['status']}, not completed")

    result = _eval_results.get(run_id)
    if not result:
        raise HTTPException(status_code=404, detail="Results not found")

    return result


@router.get(
    "/{run_id}/status",
    response_model=dict[str, Any],
    summary="Poll evaluation status",
)
async def get_eval_status(run_id: str) -> dict[str, Any]:
    """Poll the status of an evaluation run."""
    run = _eval_runs.get(run_id)
    if not run:
        raise HTTPException(status_code=404, detail=f"Eval run {run_id} not found")

    return {
        "run_id": run["id"],
        "status": run["status"],
        "created_at": run["created_at"],
        "started_at": run.get("started_at"),
        "completed_at": run.get("completed_at"),
        "metrics": run.get("metrics"),
        "error": run.get("error"),
    }


@router.post(
    "/{run_id}/cancel",
    response_model=StatusResponse,
    summary="Cancel an evaluation run",
)
async def cancel_eval_run(run_id: str) -> StatusResponse:
    """Cancel a running evaluation."""
    run = _eval_runs.get(run_id)
    if not run:
        raise HTTPException(status_code=404, detail=f"Eval run {run_id} not found")

    if run["status"] not in ("pending", "running"):
        raise HTTPException(
            status_code=409,
            detail=f"Run is already {run['status']}, cannot cancel",
        )

    run["status"] = "cancelled"
    run["completed_at"] = datetime.now(timezone.utc).isoformat()
    logger.info("Eval run %s cancelled", run_id)
    return StatusResponse(status="ok", message=f"Eval run {run_id} cancelled")


# ---------------------------------------------------------------------------
# Evaluation Comparison
# ---------------------------------------------------------------------------

@router.post(
    "/compare",
    response_model=EvalCompareResponse,
    summary="Compare evaluation runs",
)
async def compare_eval_runs(body: dict[str, Any]) -> EvalCompareResponse:
    """Compare metrics across multiple evaluation runs.

    Accepts a list of run IDs and returns a side-by-side comparison
    with statistical significance indicators.
    """
    run_ids = body.get("run_ids", [])
    if len(run_ids) < 2:
        raise HTTPException(
            status_code=422, detail="At least 2 run IDs required for comparison"
        )
    if len(run_ids) > 10:
        raise HTTPException(
            status_code=422, detail="Maximum 10 runs per comparison"
        )

    runs_data: list[dict[str, Any]] = []
    for rid in run_ids:
        run = _eval_runs.get(rid)
        if not run:
            raise HTTPException(status_code=404, detail=f"Eval run {rid} not found")
        if run["status"] != "completed":
            raise HTTPException(
                status_code=409,
                detail=f"Eval run {rid} is {run['status']}, must be completed",
            )
        runs_data.append(run)

    # Build comparison
    all_metric_keys = set()
    for rd in runs_data:
        if rd.get("metrics"):
            all_metric_keys.update(rd["metrics"].keys())

    comparisons: dict[str, list[dict[str, Any]]] = {}
    for metric in sorted(all_metric_keys):
        if metric in ("sample_count",):
            continue
        values = []
        for rd in runs_data:
            m = rd.get("metrics", {})
            values.append({"run_id": rd["id"], "value": m.get(metric, 0.0)})

        # Find best
        valid_values = [v for v in values if v["value"] is not None]
        best_id = max(valid_values, key=lambda x: x["value"])["run_id"] if valid_values else None

        comparisons[metric] = {
            "values": values,
            "best_run_id": best_id,
            "spread": (
                max(v["value"] for v in valid_values) - min(v["value"] for v in valid_values)
                if len(valid_values) > 1
                else 0.0
            ),
        }

    # Determine overall winner
    scores: dict[str, float] = {rd["id"]: 0.0 for rd in runs_data}
    for metric, comp in comparisons.items():
        if comp.get("best_run_id"):
            scores[comp["best_run_id"]] += 1.0

    winner = max(scores, key=lambda k: scores[k]) if scores else None

    return EvalCompareResponse(
        run_ids=run_ids,
        comparisons=comparisons,
        winner_run_id=winner,
        summary={
            "total_metrics": len(comparisons),
            "runs_compared": len(run_ids),
        },
    )


# ---------------------------------------------------------------------------
# Evaluation Configuration
# ---------------------------------------------------------------------------

@router.post(
    "/configs",
    response_model=EvalConfigResponse,
    status_code=201,
    summary="Create evaluation configuration",
)
async def create_eval_config(body: EvalConfigCreateRequest) -> EvalConfigResponse:
    """Create a reusable evaluation configuration.

    Stores test cases, metrics, and parameters for repeated use.
    """
    config_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()

    config = {
        "id": config_id,
        "name": body.name,
        "description": body.description or "",
        "target_type": body.target_type,
        "test_cases": body.test_cases or [],
        "metrics": body.metrics or ["accuracy", "f1", "bleu"],
        "parameters": body.parameters or {},
        "created_at": now,
        "updated_at": now,
        "created_by": body.created_by or "anonymous",
        "is_active": True,
        "run_count": 0,
    }

    _eval_configs[config_id] = config
    logger.info("Created eval config %s (name=%s)", config_id, body.name)
    return EvalConfigResponse(**config)


@router.get(
    "/configs",
    response_model=PaginatedResponse,
    summary="List evaluation configurations",
)
async def list_eval_configs(
    target_type: str | None = Query(None),
    search: str | None = Query(None),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> PaginatedResponse:
    """List evaluation configurations with optional filtering."""
    items = list(_eval_configs.values())

    if target_type:
        items = [c for c in items if c.get("target_type") == target_type]
    if search:
        q = search.lower()
        items = [
            c for c in items
            if q in c.get("name", "").lower()
            or q in c.get("description", "").lower()
        ]

    items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
    total = len(items)
    page = items[offset: offset + limit]

    return PaginatedResponse(
        items=[EvalConfigResponse(**c).model_dump() for c in page],
        total=total,
        limit=limit,
        offset=offset,
        has_more=(offset + limit) < total,
    )


@router.get(
    "/configs/{config_id}",
    response_model=EvalConfigResponse,
    summary="Get evaluation configuration",
)
async def get_eval_config(config_id: str) -> EvalConfigResponse:
    """Retrieve a specific evaluation configuration."""
    config = _eval_configs.get(config_id)
    if not config:
        raise HTTPException(status_code=404, detail=f"Config {config_id} not found")
    return EvalConfigResponse(**config)


@router.put(
    "/configs/{config_id}",
    response_model=EvalConfigResponse,
    summary="Update evaluation configuration",
)
async def update_eval_config(
    config_id: str, body: dict[str, Any]
) -> EvalConfigResponse:
    """Update an evaluation configuration."""
    config = _eval_configs.get(config_id)
    if not config:
        raise HTTPException(status_code=404, detail=f"Config {config_id} not found")

    update_data = {k: v for k, v in body.items() if k != "id"}
    config.update(update_data)
    config["updated_at"] = datetime.now(timezone.utc).isoformat()

    logger.info("Updated eval config %s", config_id)
    return EvalConfigResponse(**config)


@router.delete(
    "/configs/{config_id}",
    response_model=StatusResponse,
    summary="Delete evaluation configuration",
)
async def delete_eval_config(config_id: str) -> StatusResponse:
    """Soft-delete an evaluation configuration."""
    config = _eval_configs.get(config_id)
    if not config:
        raise HTTPException(status_code=404, detail=f"Config {config_id} not found")

    config["is_active"] = False
    config["updated_at"] = datetime.now(timezone.utc).isoformat()
    logger.info("Soft-deleted eval config %s", config_id)
    return StatusResponse(status="ok", message=f"Config {config_id} deactivated")


# ---------------------------------------------------------------------------
# Metrics Reference
# ---------------------------------------------------------------------------

@router.get(
    "/metrics/available",
    response_model=list[dict[str, Any]],
    summary="List available evaluation metrics",
)
async def list_available_metrics() -> list[dict[str, Any]]:
    """Return metadata about all supported evaluation metrics."""
    return [
        {
            "name": "accuracy",
            "description": "Exact-match accuracy between predictions and references",
            "range": [0.0, 1.0],
            "higher_is_better": True,
        },
        {
            "name": "f1",
            "description": "Token-level F1 score averaged across test cases",
            "range": [0.0, 1.0],
            "higher_is_better": True,
        },
        {
            "name": "bleu",
            "description": "Simplified BLEU-like n-gram precision score",
            "range": [0.0, 1.0],
            "higher_is_better": True,
        },
        {
            "name": "f1_std",
            "description": "Standard deviation of F1 scores across test cases",
            "range": [0.0, None],
            "higher_is_better": False,
        },
        {
            "name": "f1_min",
            "description": "Minimum F1 score across test cases (worst case)",
            "range": [0.0, 1.0],
            "higher_is_better": True,
        },
        {
            "name": "f1_max",
            "description": "Maximum F1 score across test cases (best case)",
            "range": [0.0, 1.0],
            "higher_is_better": True,
        },
        {
            "name": "sample_count",
            "description": "Number of test cases evaluated",
            "range": [0, None],
            "higher_is_better": None,
        },
    ]


# ---------------------------------------------------------------------------
# Statistics
# ---------------------------------------------------------------------------

@router.get(
    "/stats/overview",
    response_model=dict[str, Any],
    summary="Evaluation statistics",
)
async def eval_stats() -> dict[str, Any]:
    """Return aggregate evaluation statistics."""
    runs = list(_eval_runs.values())
    configs = list(_eval_configs.values())

    by_status: dict[str, int] = {}
    for r in runs:
        s = r.get("status", "unknown")
        by_status[s] = by_status.get(s, 0) + 1

    # Aggregate metrics from completed runs
    completed = [r for r in runs if r.get("status") == "completed" and r.get("metrics")]
    avg_metrics: dict[str, float] = {}
    if completed:
        metric_keys = set()
        for r in completed:
            metric_keys.update(r["metrics"].keys())
        for mk in metric_keys:
            values = [r["metrics"].get(mk, 0.0) for r in completed]
            avg_metrics[f"avg_{mk}"] = round(sum(values) / len(values), 4)

    return {
        "total_runs": len(runs),
        "runs_by_status": by_status,
        "total_configs": len(configs),
        "active_configs": sum(1 for c in configs if c.get("is_active")),
        "average_metrics": avg_metrics,
    }

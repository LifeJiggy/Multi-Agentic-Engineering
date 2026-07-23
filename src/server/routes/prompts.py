"""
Prompt management API routes.

Provides CRUD operations, prompt testing, versioning, and filtering
for prompt templates used across the multi-agent system.
"""

from __future__ import annotations

import hashlib
import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..schemas.requests import (
    PromptCreateRequest,
    PromptTestRequest,
    PromptUpdateRequest,
)
from ..schemas.responses import (
    PaginatedResponse,
    PromptResponse,
    PromptTestResponse,
    StatusResponse,
)

logger = logging.getLogger(__name__)
router = APIRouter()


# ---------------------------------------------------------------------------
# In-memory store (replace with database in production)
# ---------------------------------------------------------------------------

_prompt_store: dict[str, dict[str, Any]] = {}
_prompt_versions: dict[str, list[dict[str, Any]]] = {}


def _get_prompt(prompt_id: str) -> dict[str, Any] | None:
    return _prompt_store.get(prompt_id)


def _list_prompts(
    *,
    search: str | None = None,
    tags: list[str] | None = None,
    creator: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    """Filter and paginate prompts from the in-memory store."""
    items = list(_prompt_store.values())

    if search:
        q = search.lower()
        items = [
            p for p in items
            if q in p.get("name", "").lower()
            or q in p.get("description", "").lower()
            or q in p.get("template", "").lower()
        ]

    if tags:
        tag_set = set(tags)
        items = [p for p in items if tag_set.intersection(p.get("tags", []))]

    if creator:
        items = [p for p in items if p.get("creator") == creator]

    total = len(items)
    page = items[offset: offset + limit]
    return page, total


# ---------------------------------------------------------------------------
# CRUD Endpoints
# ---------------------------------------------------------------------------

@router.post(
    "",
    response_model=PromptResponse,
    status_code=201,
    summary="Create a new prompt",
)
async def create_prompt(body: PromptCreateRequest) -> PromptResponse:
    """Create a new prompt template.

    Generates a unique ID and initial version history entry.
    The prompt is stored with metadata including creator, tags,
    and a content hash for deduplication.
    """
    prompt_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    content_hash = hashlib.sha256(body.template.encode()).hexdigest()[:16]

    prompt = {
        "id": prompt_id,
        "name": body.name,
        "description": body.description or "",
        "template": body.template,
        "variables": body.variables or [],
        "tags": body.tags or [],
        "creator": body.creator or "anonymous",
        "version": 1,
        "content_hash": content_hash,
        "created_at": now,
        "updated_at": now,
        "metadata": body.metadata or {},
        "is_active": True,
    }

    _prompt_store[prompt_id] = prompt
    _prompt_versions[prompt_id] = [
        {"version": 1, "template": body.template, "created_at": now, "content_hash": content_hash}
    ]

    logger.info("Created prompt %s (name=%s, version=1)", prompt_id, body.name)
    return PromptResponse(**prompt)


@router.get(
    "",
    response_model=PaginatedResponse,
    summary="List and filter prompts",
)
async def list_prompts(
    search: str | None = Query(None, description="Search in name, description, template"),
    tags: str | None = Query(None, description="Comma-separated tag filter"),
    creator: str | None = Query(None, description="Filter by creator"),
    is_active: bool | None = Query(None, description="Filter by active status"),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> PaginatedResponse:
    """List prompts with optional filtering and pagination.

    Supports full-text search across name, description, and template fields.
    Tags are filtered as an AND operation.
    """
    tag_list = [t.strip() for t in tags.split(",")] if tags else None
    page, total = _list_prompts(
        search=search, tags=tag_list, creator=creator, limit=limit, offset=offset
    )

    # Apply active filter after pagination (could be optimized)
    if is_active is not None:
        page = [p for p in page if p.get("is_active") == is_active]
        # Re-count for accurate pagination
        all_filtered = [p for p in list(_prompt_store.values()) if p.get("is_active") == is_active]
        total = len(all_filtered)

    items = [PromptResponse(**p) for p in page]
    return PaginatedResponse(
        items=[item.model_dump() for item in items],
        total=total,
        limit=limit,
        offset=offset,
        has_more=(offset + limit) < total,
    )


@router.get(
    "/{prompt_id}",
    response_model=PromptResponse,
    summary="Get prompt by ID",
)
async def get_prompt(prompt_id: str) -> PromptResponse:
    """Retrieve a single prompt by its unique identifier."""
    prompt = _get_prompt(prompt_id)
    if not prompt:
        raise HTTPException(status_code=404, detail=f"Prompt {prompt_id} not found")
    return PromptResponse(**prompt)


@router.put(
    "/{prompt_id}",
    response_model=PromptResponse,
    summary="Update a prompt",
)
async def update_prompt(
    prompt_id: str, body: PromptUpdateRequest
) -> PromptResponse:
    """Update an existing prompt.

    If the template content changes, a new version is automatically created
    and the prompt's version counter is incremented.
    """
    prompt = _get_prompt(prompt_id)
    if not prompt:
        raise HTTPException(status_code=404, detail=f"Prompt {prompt_id} not found")

    now = datetime.now(timezone.utc).isoformat()
    update_data = body.model_dump(exclude_unset=True)

    template_changed = False
    if "template" in update_data:
        new_hash = hashlib.sha256(update_data["template"].encode()).hexdigest()[:16]
        if new_hash != prompt.get("content_hash"):
            template_changed = True
            prompt["version"] += 1
            prompt["content_hash"] = new_hash
            _prompt_versions.setdefault(prompt_id, []).append(
                {
                    "version": prompt["version"],
                    "template": update_data["template"],
                    "created_at": now,
                    "content_hash": new_hash,
                }
            )

    prompt.update(update_data)
    prompt["updated_at"] = now

    logger.info(
        "Updated prompt %s (version=%s, template_changed=%s)",
        prompt_id,
        prompt["version"],
        template_changed,
    )
    return PromptResponse(**prompt)


@router.delete(
    "/{prompt_id}",
    response_model=StatusResponse,
    summary="Delete a prompt",
)
async def delete_prompt(prompt_id: str) -> StatusResponse:
    """Soft-delete a prompt by marking it inactive.

    The prompt data is retained for version history integrity.
    """
    prompt = _get_prompt(prompt_id)
    if not prompt:
        raise HTTPException(status_code=404, detail=f"Prompt {prompt_id} not found")

    prompt["is_active"] = False
    prompt["updated_at"] = datetime.now(timezone.utc).isoformat()
    logger.info("Soft-deleted prompt %s", prompt_id)
    return StatusResponse(status="ok", message=f"Prompt {prompt_id} deactivated")


# ---------------------------------------------------------------------------
# Versioning
# ---------------------------------------------------------------------------

@router.get(
    "/{prompt_id}/versions",
    response_model=list[dict[str, Any]],
    summary="List prompt versions",
)
async def list_prompt_versions(prompt_id: str) -> list[dict[str, Any]]:
    """Return the full version history for a prompt."""
    if prompt_id not in _prompt_store:
        raise HTTPException(status_code=404, detail=f"Prompt {prompt_id} not found")
    versions = _prompt_versions.get(prompt_id, [])
    return versions


@router.get(
    "/{prompt_id}/versions/{version}",
    response_model=dict[str, Any],
    summary="Get a specific prompt version",
)
async def get_prompt_version(prompt_id: str, version: int) -> dict[str, Any]:
    """Retrieve the template and metadata for a specific version."""
    if prompt_id not in _prompt_store:
        raise HTTPException(status_code=404, detail=f"Prompt {prompt_id} not found")

    versions = _prompt_versions.get(prompt_id, [])
    for v in versions:
        if v["version"] == version:
            return v

    raise HTTPException(
        status_code=404,
        detail=f"Version {version} not found for prompt {prompt_id}",
    )


@router.post(
    "/{prompt_id}/rollback/{version}",
    response_model=PromptResponse,
    summary="Rollback prompt to a previous version",
)
async def rollback_prompt(prompt_id: str, version: int) -> PromptResponse:
    """Rollback a prompt to a previously stored version.

    Creates a new version entry that copies the target version's template,
    preserving the full version history.
    """
    prompt = _get_prompt(prompt_id)
    if not prompt:
        raise HTTPException(status_code=404, detail=f"Prompt {prompt_id} not found")

    versions = _prompt_versions.get(prompt_id, [])
    target = None
    for v in versions:
        if v["version"] == version:
            target = v
            break

    if not target:
        raise HTTPException(
            status_code=404,
            detail=f"Version {version} not found for prompt {prompt_id}",
        )

    now = datetime.now(timezone.utc).isoformat()
    new_version = prompt["version"] + 1
    prompt["template"] = target["template"]
    prompt["content_hash"] = target["content_hash"]
    prompt["version"] = new_version
    prompt["updated_at"] = now

    _prompt_versions[prompt_id].append(
        {
            "version": new_version,
            "template": target["template"],
            "created_at": now,
            "content_hash": target["content_hash"],
            "rollback_from": version,
        }
    )

    logger.info(
        "Rolled back prompt %s from v%d to v%d (new v%d)",
        prompt_id,
        prompt["version"] - 1,
        version,
        new_version,
    )
    return PromptResponse(**prompt)


# ---------------------------------------------------------------------------
# Prompt Testing
# ---------------------------------------------------------------------------

@router.post(
    "/test",
    response_model=PromptTestResponse,
    summary="Test a prompt template",
)
async def test_prompt(body: PromptTestRequest) -> PromptTestResponse:
    """Render a prompt template with provided variables and return the result.

    This endpoint does not execute the prompt against an LLM — it performs
    variable substitution only, useful for template validation and preview.
    """
    template = body.template
    variables = body.variables or {}
    errors: list[str] = []
    rendered = template

    # Extract variable placeholders ({var_name} style)
    import re
    placeholders = set(re.findall(r"\{(\w+)\}", template))

    for ph in placeholders:
        if ph in variables:
            rendered = rendered.replace(f"{{{ph}}}", str(variables[ph]))
        else:
            errors.append(f"Missing variable: {ph}")

    # Check for unused variables
    unused = set(variables.keys()) - placeholders
    if unused:
        errors.append(f"Unused variables: {', '.join(sorted(unused))}")

    return PromptTestResponse(
        rendered=rendered,
        placeholders=sorted(placeholders),
        variables_provided=sorted(variables.keys()),
        errors=errors,
        is_valid=len(errors) == 0,
    )


@router.post(
    "/validate",
    response_model=StatusResponse,
    summary="Validate a prompt template",
)
async def validate_prompt_template(
    template: str = Query(...), required_vars: str = Query("", description="Comma-separated required vars")
) -> StatusResponse:
    """Validate a prompt template for syntax and required variables."""
    import re
    placeholders = set(re.findall(r"\{(\w+)\}", template))
    required = {v.strip() for v in required_vars.split(",") if v.strip()} if required_vars else set()

    missing = required - placeholders
    if missing:
        raise HTTPException(
            status_code=422,
            detail=f"Template missing required variables: {', '.join(sorted(missing))}",
        )

    return StatusResponse(status="ok", message="Template is valid")


# ---------------------------------------------------------------------------
# Bulk Operations
# ---------------------------------------------------------------------------

@router.post(
    "/bulk",
    response_model=list[PromptResponse],
    status_code=201,
    summary="Bulk create prompts",
)
async def bulk_create_prompts(
    prompts: list[PromptCreateRequest],
) -> list[PromptResponse]:
    """Create multiple prompts in a single request.

    Maximum 50 prompts per request. Returns the list of created prompts
    in the same order as the input.
    """
    if len(prompts) > 50:
        raise HTTPException(status_code=422, detail="Maximum 50 prompts per bulk request")

    created: list[PromptResponse] = []
    for body in prompts:
        prompt_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()
        content_hash = hashlib.sha256(body.template.encode()).hexdigest()[:16]

        prompt = {
            "id": prompt_id,
            "name": body.name,
            "description": body.description or "",
            "template": body.template,
            "variables": body.variables or [],
            "tags": body.tags or [],
            "creator": body.creator or "anonymous",
            "version": 1,
            "content_hash": content_hash,
            "created_at": now,
            "updated_at": now,
            "metadata": body.metadata or {},
            "is_active": True,
        }
        _prompt_store[prompt_id] = prompt
        _prompt_versions[prompt_id] = [
            {"version": 1, "template": body.template, "created_at": now, "content_hash": content_hash}
        ]
        created.append(PromptResponse(**prompt))

    logger.info("Bulk created %d prompts", len(created))
    return created


@router.post(
    "/search",
    response_model=PaginatedResponse,
    summary="Advanced prompt search",
)
async def advanced_search(
    body: dict[str, Any],
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> PaginatedResponse:
    """Search prompts with advanced filters (POST body for complex queries)."""
    items = list(_prompt_store.values())

    if "template_contains" in body:
        q = body["template_contains"].lower()
        items = [p for p in items if q in p.get("template", "").lower()]

    if "created_after" in body:
        after = body["created_after"]
        items = [p for p in items if p.get("created_at", "") >= after]

    if "min_version" in body:
        items = [p for p in items if p.get("version", 0) >= body["min_version"]]

    total = len(items)
    page = items[offset: offset + limit]
    response_items = [PromptResponse(**p).model_dump() for p in page]
    return PaginatedResponse(
        items=response_items,
        total=total,
        limit=limit,
        offset=offset,
        has_more=(offset + limit) < total,
    )


# ---------------------------------------------------------------------------
# Statistics
# ---------------------------------------------------------------------------

@router.get(
    "/stats/overview",
    response_model=dict[str, Any],
    summary="Prompt statistics",
)
async def prompt_stats() -> dict[str, Any]:
    """Return aggregate statistics about stored prompts."""
    prompts = list(_prompt_store.values())
    total = len(prompts)
    active = sum(1 for p in prompts if p.get("is_active"))
    total_versions = sum(len(v) for v in _prompt_versions.values())
    all_tags: dict[str, int] = {}
    for p in prompts:
        for tag in p.get("tags", []):
            all_tags[tag] = all_tags.get(tag, 0) + 1

    creators: dict[str, int] = {}
    for p in prompts:
        c = p.get("creator", "anonymous")
        creators[c] = creators.get(c, 0) + 1

    return {
        "total_prompts": total,
        "active_prompts": active,
        "inactive_prompts": total - active,
        "total_versions": total_versions,
        "top_tags": sorted(all_tags.items(), key=lambda x: -x[1])[:10],
        "creators": creators,
    }

"""Universal query endpoint."""

from __future__ import annotations

import time
from datetime import datetime
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from openquery.core.cache import make_key
from openquery.server.deps import get_cache, get_health_monitor, get_rate_limiter
from openquery.sources import get_source
from openquery.sources.base import DocumentType, QueryInput

router = APIRouter()


class QueryRequest(BaseModel):
    """Request body for the universal query endpoint."""

    source: str
    document_type: DocumentType
    document_number: str
    bypass_cache: bool = False
    audit: bool = False  # Capture screenshots + network log + PDF evidence


class QueryResponse(BaseModel):
    """Response envelope."""

    ok: bool = True
    source: str = ""
    queried_at: datetime | None = None
    cached: bool = False
    latency_ms: int = 0
    data: dict[str, Any] = {}
    error: str | None = None
    detail: str | None = None
    retryable: bool = False
    audit: dict[str, Any] | None = None  # AuditRecord when audit=True


@router.post("/query", response_model=QueryResponse)
async def query(req: QueryRequest) -> QueryResponse:
    """Query a data source."""
    start = time.monotonic()
    cache = get_cache()
    limiter = get_rate_limiter()

    # Check cache
    cache_key = make_key(req.source, req.document_type, req.document_number)
    if not req.bypass_cache:
        cached = cache.get(cache_key)
        if cached:
            elapsed = int((time.monotonic() - start) * 1000)
            return QueryResponse(
                source=req.source,
                queried_at=datetime.now(),
                cached=True,
                latency_ms=elapsed,
                data=cached,
            )

    # Get source
    try:
        src = get_source(req.source)
    except KeyError as e:
        return QueryResponse(ok=False, source=req.source, error="unknown_source", detail=str(e))

    # Circuit breaker check
    monitor = get_health_monitor()
    if not monitor.is_available(req.source):
        return QueryResponse(
            ok=False,
            source=req.source,
            error="circuit_open",
            detail=f"Source {req.source} temporarily unavailable due to repeated failures",
            retryable=True,
        )

    # Rate limit
    if not limiter.is_allowed(req.source):
        return QueryResponse(
            ok=False,
            source=req.source,
            error="rate_limited",
            detail=f"Too many requests for {req.source}",
            retryable=True,
        )

    # Execute query
    try:
        from openquery.core.browser import source_scope

        with source_scope(req.source):
            result = src.query(
                QueryInput(
                    document_type=req.document_type,
                    document_number=req.document_number,
                    audit=req.audit,
                )
            )
        data = result.model_dump(mode="json")

        # Extract audit record if present
        audit_data = None
        if req.audit and hasattr(result, "audit") and result.audit is not None:
            audit_data = result.audit.model_dump(mode="json")

        # Cache result (without audit data)
        cache.set(cache_key, data)

        elapsed = int((time.monotonic() - start) * 1000)
        monitor.record_success(req.source, elapsed)
        return QueryResponse(
            source=req.source,
            queried_at=datetime.now(),
            latency_ms=elapsed,
            data=data,
            audit=audit_data,
        )
    except Exception as e:
        elapsed = int((time.monotonic() - start) * 1000)
        monitor.record_failure(req.source, str(e))
        return QueryResponse(
            ok=False,
            source=req.source,
            queried_at=datetime.now(),
            latency_ms=elapsed,
            error=type(e).__name__,
            detail=str(e),
            retryable="captcha" in str(e).lower(),
        )

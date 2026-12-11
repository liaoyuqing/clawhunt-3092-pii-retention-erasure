"""Back-office endpoints for the content administrator."""
from __future__ import annotations

import hmac
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_session
from app.pii import erasure
from app.pii.storage import ObjectStorage, get_storage

router = APIRouter(prefix="/api/site-admin/privacy", tags=["site-admin-privacy"])

ERASURE_STATUSES = ("pending", "done", "rejected")


def require_site_admin(
    authorization: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> str:
    """S2-IAM stub: a bearer token of a content administrator.

    The real deployment replaces this dependency with the IAM role and data-scope check.
    """
    expected = settings.site_admin_token
    if not expected:
        raise HTTPException(status_code=503, detail={"code": "admin_token_unconfigured"})
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail={"code": "missing_credentials"})
    token = authorization.split(" ", 1)[1].strip()
    if not hmac.compare_digest(token, expected):
        raise HTTPException(status_code=403, detail={"code": "forbidden"})
    return "site-admin"


class ResolveIn(BaseModel):
    action: Literal["approve", "reject"]
    note: str | None = None


def serialize(request) -> dict:
    return {
        "id": str(request.id),
        "request_no": request.request_no,
        "status": request.status,
        "mobile_masked": request.mobile_masked,
        "member_scope": request.member_scope,
        "subject_refs": request.subject_refs,
        "resolution_note": request.resolution_note,
        "requested_at": request.requested_at.isoformat(),
        "resolved_at": request.resolved_at.isoformat() if request.resolved_at else None,
        "resolved_by": request.resolved_by,
        "sms_verified_at": request.sms_verified_at.isoformat(),
    }


@router.get("/erasure-requests")
def list_requests(
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    session: Session = Depends(get_session),
    _: str = Depends(require_site_admin),
) -> dict:
    if status is not None and status not in ERASURE_STATUSES:
        raise HTTPException(status_code=422, detail={"code": "invalid_status"})
    rows, total = erasure.list_erasure_requests(session, status=status, page=page, page_size=page_size)
    return {"items": [serialize(row) for row in rows], "page": page, "page_size": page_size, "total": total}


@router.post("/erasure-requests/{request_id}/resolve")
def resolve_request(
    request_id: uuid.UUID,
    payload: ResolveIn,
    session: Session = Depends(get_session),
    storage: ObjectStorage = Depends(get_storage),
    actor: str = Depends(require_site_admin),
) -> dict:
    try:
        request, purged = erasure.resolve_erasure_request(
            session,
            storage,
            request_id=request_id,
            action=payload.action,
            note=payload.note,
            actor=actor,
        )
    except erasure.ErasureRequestNotFound as exc:
        raise HTTPException(status_code=404, detail={"code": "request_not_found"}) from exc
    except erasure.MemberScopeError as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "member_scope", "message": erasure.MEMBER_REDIRECT_MESSAGE},
        ) from exc
    except erasure.ErasureStateError as exc:
        raise HTTPException(status_code=409, detail={"code": "invalid_state", "message": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "invalid_request", "message": str(exc)}) from exc
    return {"request": serialize(request), "purged": purged}

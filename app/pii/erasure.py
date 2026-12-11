"""Erasure request lifecycle: verify SMS, match site-side subjects, resolve via anonymisation."""
from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import SiteApplication, SiteAppointment, SitePrivacyErasureRequest
from app.pii import anonymizer
from app.pii.hashing import hash_mobile, mask_mobile, normalize_mobile
from app.pii.member_directory import MemberDirectory
from app.pii.sms import SmsCodeService, SmsVerificationFailed
from app.pii.storage import ObjectStorage

MEMBER_REDIRECT_MESSAGE = "该手机号属于已签约会员，官网侧不删除数据，已转会员数据中台处理。"


class ErasureRequestNotFound(LookupError):
    pass


class ErasureStateError(RuntimeError):
    """The request is not in a state that allows the requested transition."""


class MemberScopeError(RuntimeError):
    """The request belongs to a signed member and must be handled by the member data centre."""

    def __init__(self) -> None:
        super().__init__(MEMBER_REDIRECT_MESSAGE)


@dataclass(frozen=True)
class ErasureSubmission:
    request: SitePrivacyErasureRequest
    matched: int


def _new_request_no(now: datetime) -> str:
    return f"ER{now:%Y%m%d}{secrets.token_hex(3).upper()}"


def find_site_subjects(session: Session, mobile: str, mobile_hash: str) -> list[dict]:
    """Locate the live site-side copies that a verified erasure request may target."""
    digits = normalize_mobile(mobile)
    refs: list[dict] = []
    applications = session.scalars(
        select(SiteApplication).where(
            SiteApplication.anonymized_at.is_(None),
            SiteApplication.deleted_at.is_(None),
            or_(SiteApplication.mobile == digits, SiteApplication.mobile_hash == mobile_hash),
        )
    ).all()
    for row in applications:
        refs.append({"subject_type": "application", "subject_id": str(row.id), "subject_no": row.application_no})
    appointments = session.scalars(
        select(SiteAppointment).where(
            SiteAppointment.anonymized_at.is_(None),
            SiteAppointment.deleted_at.is_(None),
            or_(SiteAppointment.mobile == digits, SiteAppointment.mobile_hash == mobile_hash),
        )
    ).all()
    for row in appointments:
        refs.append({"subject_type": "appointment", "subject_id": str(row.id), "subject_no": row.appointment_no})
    return refs


def create_erasure_request(
    session: Session,
    *,
    mobile: str,
    code: str,
    sms: SmsCodeService,
    members: MemberDirectory,
    settings: Settings,
    challenge_id: str | None = None,
    now: datetime | None = None,
) -> ErasureSubmission:
    """Create a pending erasure request only after the SMS code verifies.

    A signed member is recorded as rejected with a note that the member data centre owns the
    deletion; nothing on the site side is touched. The raw mobile is never persisted: only a
    masked form and a keyed hash are kept.
    """
    if not sms.verify(mobile, code, challenge_id):
        raise SmsVerificationFailed("短信验证码校验未通过")
    moment = now or anonymizer.utcnow()
    digits = normalize_mobile(mobile)
    mobile_hash = hash_mobile(digits, settings.pii_hash_pepper)
    is_member = members.is_signed_member(mobile_hash)
    refs = [] if is_member else find_site_subjects(session, digits, mobile_hash)

    request = SitePrivacyErasureRequest(
        request_no=_new_request_no(moment),
        mobile_masked=mask_mobile(digits),
        mobile_hash=mobile_hash,
        status="rejected" if is_member else "pending",
        subject_refs=refs,
        member_scope=is_member,
        resolution_note=MEMBER_REDIRECT_MESSAGE if is_member else None,
        sms_verified_at=moment,
        requested_at=moment,
        resolved_at=moment if is_member else None,
    )
    session.add(request)
    session.flush()
    return ErasureSubmission(request=request, matched=len(refs))


def resolve_erasure_request(
    session: Session,
    storage: ObjectStorage,
    *,
    request_id: uuid.UUID,
    action: str,
    note: str | None,
    actor: str,
    now: datetime | None = None,
) -> tuple[SitePrivacyErasureRequest, list[dict]]:
    """Approve (anonymise every matched subject) or reject one erasure request."""
    request = session.get(SitePrivacyErasureRequest, request_id, with_for_update=True)
    if request is None:
        raise ErasureRequestNotFound(f"erasure request {request_id} not found")
    if request.member_scope:
        raise MemberScopeError()
    if request.status != "pending":
        raise ErasureStateError(f"request is {request.status}, only pending requests can be resolved")
    if action not in ("approve", "reject"):
        raise ValueError("action must be approve or reject")
    if action == "reject" and not (note or "").strip():
        raise ValueError("note is required when rejecting a request")

    moment = now or anonymizer.utcnow()
    purged: list[dict] = []
    if action == "approve":
        for ref in request.subject_refs:
            outcome = anonymizer.anonymize_subject(
                session,
                storage,
                subject_type=ref["subject_type"],
                subject_id=uuid.UUID(ref["subject_id"]),
                reason=anonymizer.REASON_ERASURE,
                erasure_request_id=request.id,
                now=moment,
            )
            purged.append(
                {
                    "subject_type": outcome.subject_type,
                    "subject_no": outcome.subject_no,
                    "fields": list(outcome.fields),
                    "already_anonymized": outcome.already_anonymized,
                }
            )
    request.status = "done" if action == "approve" else "rejected"
    request.resolution_note = note
    request.resolved_at = moment
    request.resolved_by = actor
    request.updated_at = moment
    session.flush()
    return request, purged


def list_erasure_requests(
    session: Session, *, status: str | None = None, page: int = 1, page_size: int = 20
) -> tuple[list[SitePrivacyErasureRequest], int]:
    stmt = select(SitePrivacyErasureRequest)
    count_stmt = select(func.count()).select_from(SitePrivacyErasureRequest)
    if status:
        stmt = stmt.where(SitePrivacyErasureRequest.status == status)
        count_stmt = count_stmt.where(SitePrivacyErasureRequest.status == status)
    total = int(session.execute(count_stmt).scalar_one())
    rows = session.scalars(
        stmt.order_by(SitePrivacyErasureRequest.requested_at.desc(), SitePrivacyErasureRequest.request_no.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return list(rows), total

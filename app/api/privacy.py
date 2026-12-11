"""Public erasure-request endpoints used by the /privacy page."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_session
from app.pii import erasure
from app.pii.member_directory import MemberDirectory, get_member_directory
from app.pii.sms import SmsCodeService, SmsRateLimited, SmsVerificationFailed, get_sms_service

router = APIRouter(prefix="/api/site/privacy", tags=["site-privacy"])


class SmsCodeIn(BaseModel):
    mobile: str = Field(min_length=6, max_length=32)


class ErasureIn(BaseModel):
    mobile: str = Field(min_length=6, max_length=32)
    code: str = Field(min_length=4, max_length=8)
    challenge_id: str | None = None


@router.post("/sms-codes", status_code=202)
def request_sms_code(
    payload: SmsCodeIn,
    sms: SmsCodeService = Depends(get_sms_service),
) -> dict:
    try:
        challenge = sms.issue(payload.mobile, purpose="erasure_request")
    except SmsRateLimited as exc:
        raise HTTPException(status_code=429, detail={"code": "sms_rate_limited", "message": str(exc)}) from exc
    return {"challenge_id": challenge.challenge_id, "expires_in": challenge.expires_in}


@router.post("/erasure-requests", status_code=201)
def create_erasure_request(
    payload: ErasureIn,
    session: Session = Depends(get_session),
    sms: SmsCodeService = Depends(get_sms_service),
    members: MemberDirectory = Depends(get_member_directory),
    settings: Settings = Depends(get_settings),
) -> dict:
    try:
        submission = erasure.create_erasure_request(
            session,
            mobile=payload.mobile,
            code=payload.code,
            challenge_id=payload.challenge_id,
            sms=sms,
            members=members,
            settings=settings,
        )
    except SmsVerificationFailed as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "sms_verification_failed",
                "message": "短信验证码校验未通过，删除申请未创建",
            },
        ) from exc
    except SmsRateLimited as exc:
        raise HTTPException(status_code=429, detail={"code": "sms_rate_limited", "message": str(exc)}) from exc

    request = submission.request
    if request.member_scope:
        message = erasure.MEMBER_REDIRECT_MESSAGE
    else:
        message = "删除申请已受理，内容管理员处理后将清理官网侧个人信息副本。"
    return {
        "id": str(request.id),
        "request_no": request.request_no,
        "status": request.status,
        "matched_subjects": submission.matched,
        "message": message,
    }

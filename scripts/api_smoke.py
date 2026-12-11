"""End-to-end API walkthrough used for the delivery evidence log.

Runs against the schema selected by DATABASE_URL / APP_DB_SEARCH_PATH and prints every
status code so the reviewer can compare it with the acceptance criteria.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import func, select

import _bootstrap  # noqa: F401  (adds the repository root to sys.path)

from app.config import get_settings
from app.db import get_session_factory
from app.main import create_app
from app.models import SiteApplication, SitePiiPurgeLog, SitePrivacyErasureRequest
from app.pii.hashing import hash_mobile
from app.pii.sms import InMemorySmsCodeService, get_sms_service

MOBILE = "13800002001"
NOW = datetime.now(timezone.utc)


def seed() -> str:
    session = get_session_factory()()
    try:
        row = SiteApplication(
            application_no="APP-SMOKE-1",
            contact_name="钱七",
            mobile=MOBILE,
            mobile_hash=hash_mobile(MOBILE, get_settings().pii_hash_pepper),
            wechat_id="wx_smoke",
            industry_direction="智能制造",
            source="website",
            submitted_at=NOW - timedelta(days=20),
            lead_sync_status="synced",
            synced_to_lead_at=NOW - timedelta(days=5),
        )
        session.add(row)
        session.commit()
        print("seeded application", row.application_no, "mobile", row.mobile)
        return str(row.id)
    finally:
        session.close()


def main() -> int:
    seed()
    sms = InMemorySmsCodeService()
    app = create_app()
    app.dependency_overrides[get_sms_service] = lambda: sms
    client = TestClient(app)

    page = client.get("/privacy")
    print("GET /privacy ->", page.status_code, "has_entry=", "申请删除我的信息" in page.text)

    wrong = client.post(
        "/api/site/privacy/erasure-requests",
        json={"mobile": MOBILE, "code": "000000"},
    )
    print("POST /api/site/privacy/erasure-requests (no valid code) ->", wrong.status_code, wrong.json())

    challenge = sms.issue(MOBILE)
    created = client.post(
        "/api/site/privacy/erasure-requests",
        json={"mobile": MOBILE, "code": challenge.code, "challenge_id": challenge.challenge_id},
    )
    print("POST /api/site/privacy/erasure-requests (verified) ->", created.status_code, created.json())

    no_token = client.get("/api/site-admin/privacy/erasure-requests")
    print("GET /api/site-admin/privacy/erasure-requests (no token) ->", no_token.status_code)
    headers = {"Authorization": "Bearer " + get_settings().site_admin_token}
    listed = client.get("/api/site-admin/privacy/erasure-requests?status=pending", headers=headers)
    print("GET /api/site-admin/privacy/erasure-requests (admin) ->", listed.status_code, listed.json()["total"])
    request_id = created.json()["id"]
    resolved = client.post(
        "/api/site-admin/privacy/erasure-requests/" + request_id + "/resolve",
        json={"action": "approve", "note": "smoke: identity checked"},
        headers=headers,
    )
    body = resolved.json()
    print("POST .../resolve ->", resolved.status_code, body["request"]["status"], body["purged"])

    session = get_session_factory()()
    try:
        logs = session.execute(select(func.count()).select_from(SitePiiPurgeLog)).scalar_one()
        requests = session.execute(select(func.count()).select_from(SitePrivacyErasureRequest)).scalar_one()
        row = session.scalars(select(SiteApplication).where(SiteApplication.application_no == "APP-SMOKE-1")).one()
        print("db state purge_log=", logs, "erasure_requests=", requests, "contact_name=", row.contact_name)
        print("db state mobile=", row.mobile, "application_no=", row.application_no)
    finally:
        session.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

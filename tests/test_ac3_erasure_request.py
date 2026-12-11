"""AC3: an erasure request without a passing SMS check is rejected and writes nothing."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select, text

from app.models import SiteApplication, SitePrivacyErasureRequest
from app.pii.hashing import hash_mobile
from app.pii.sms import InMemorySmsCodeService
from tests.conftest import NOW, PEPPER


def _request_count(session) -> int:
    return int(session.execute(select(func.count()).select_from(SitePrivacyErasureRequest)).scalar_one())


def test_wrong_sms_code_is_rejected_and_no_record_is_created(session, client_factory):
    sms = InMemorySmsCodeService()
    challenge = sms.issue("13800000001")
    wrong = "000000" if challenge.code != "000000" else "111111"
    client = client_factory(sms_=sms)

    response = client.post(
        "/api/site/privacy/erasure-requests",
        json={"mobile": "13800000001", "code": wrong, "challenge_id": challenge.challenge_id},
    )

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "sms_verification_failed"
    assert _request_count(session) == 0


def test_submission_without_any_code_is_rejected(session, client_factory):
    client = client_factory()
    response = client.post("/api/site/privacy/erasure-requests", json={"mobile": "13800000001", "code": ""})
    assert response.status_code == 422
    assert _request_count(session) == 0


def test_expired_code_is_rejected(session, client_factory):
    sms = InMemorySmsCodeService(ttl_seconds=300)
    challenge = sms.issue("13800000001")
    sms._codes[challenge.challenge_id]["expires_at"] = 0
    client = client_factory(sms_=sms)
    response = client.post(
        "/api/site/privacy/erasure-requests",
        json={"mobile": "13800000001", "code": challenge.code, "challenge_id": challenge.challenge_id},
    )
    assert response.status_code == 422
    assert _request_count(session) == 0


def test_code_cannot_be_reused(session, client_factory):
    sms = InMemorySmsCodeService()
    challenge = sms.issue("13800000001")
    client = client_factory(sms_=sms)
    payload = {"mobile": "13800000001", "code": challenge.code, "challenge_id": challenge.challenge_id}
    assert client.post("/api/site/privacy/erasure-requests", json=payload).status_code == 201
    assert client.post("/api/site/privacy/erasure-requests", json=payload).status_code == 422
    assert _request_count(session) == 1


def test_verified_request_is_created_as_pending(session, client_factory, make_application):
    app_row = make_application(mobile="13800000001", synced_to_lead_at=NOW - timedelta(days=5))
    sms = InMemorySmsCodeService()
    challenge = sms.issue("13800000001")
    client = client_factory(sms_=sms)

    response = client.post(
        "/api/site/privacy/erasure-requests",
        json={"mobile": "13800000001", "code": challenge.code, "challenge_id": challenge.challenge_id},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "pending"
    assert body["matched_subjects"] == 1
    assert body["request_no"].startswith("ER")
    session.expire_all()
    record = session.scalars(select(SitePrivacyErasureRequest)).one()
    assert record.status == "pending"
    assert record.mobile_masked == "138****0001"
    assert record.mobile_hash == hash_mobile("13800000001", PEPPER)
    assert record.subject_refs[0]["subject_no"] == app_row.application_no
    assert record.sms_verified_at is not None


def test_erasure_table_stores_no_raw_mobile(schema, session):
    columns = session.execute(
        text(
            "select column_name from information_schema.columns "
            "where table_schema = :schema and table_name = 'site_privacy_erasure_request'"
        ),
        {"schema": schema},
    ).scalars().all()
    assert "mobile_masked" in columns
    assert "mobile_hash" in columns
    assert "mobile" not in columns


def test_signed_member_request_is_rejected_and_points_to_member_center(session, client_factory, make_application):
    row = make_application(mobile="13800000009", synced_to_lead_at=NOW - timedelta(days=5))
    sms = InMemorySmsCodeService()
    challenge = sms.issue("13800000009")
    from app.pii.member_directory import MockMemberDirectory

    members = MockMemberDirectory({hash_mobile("13800000009", PEPPER)})
    client = client_factory(sms_=sms, members_=members)

    response = client.post(
        "/api/site/privacy/erasure-requests",
        json={"mobile": "13800000009", "code": challenge.code, "challenge_id": challenge.challenge_id},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "rejected"
    assert "会员数据中台" in body["message"]
    assert body["matched_subjects"] == 0
    session.expire_all()
    record = session.scalars(select(SitePrivacyErasureRequest)).one()
    assert record.member_scope is True
    assert record.status == "rejected"
    assert "会员数据中台" in record.resolution_note
    assert session.get(SiteApplication, row.id).mobile == "13800000009"


def test_sms_issue_is_rate_limited_per_mobile(client_factory):
    sms = InMemorySmsCodeService(cooldown_seconds=60)
    client = client_factory(sms_=sms)
    assert client.post("/api/site/privacy/sms-codes", json={"mobile": "13800000002"}).status_code == 202
    second = client.post("/api/site/privacy/sms-codes", json={"mobile": "13800000002"})
    assert second.status_code == 429
    assert second.json()["detail"]["code"] == "sms_rate_limited"


def test_privacy_page_exposes_the_erasure_entry(client_factory):
    client = client_factory()
    response = client.get("/privacy")
    assert response.status_code == 200
    html = response.text
    assert "申请删除我的信息" in html
    assert "短信验证码" in html
    assert "/api/site/privacy/erasure-requests" in html
    assert "/api/site/privacy/sms-codes" in html

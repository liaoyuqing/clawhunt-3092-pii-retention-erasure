"""AC4: every anonymisation leaves exactly one purge log whose fields match the real changes."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select

from app.models import SiteApplication, SitePiiPurgeLog, SitePrivacyErasureRequest
from app.pii.hashing import hash_mobile
from app.pii.sms import InMemorySmsCodeService
from tests.conftest import NOW, PEPPER

APP_FIELDS = ("contact_name", "mobile", "wechat_id", "mobile_hash")
APT_FIELDS = ("visitor_name", "mobile", "wechat_id", "mobile_hash")


def _log_count(session) -> int:
    return int(session.execute(select(func.count()).select_from(SitePiiPurgeLog)).scalar_one())


def test_application_log_fields_equal_actual_changes(session, purge, make_application):
    row = make_application(synced_to_lead_at=NOW - timedelta(days=31))
    before = {field: getattr(row, field) for field in APP_FIELDS}

    purge()

    session.expire_all()
    row = session.get(SiteApplication, row.id)
    after = {field: getattr(row, field) for field in APP_FIELDS}
    changed = sorted(field for field in APP_FIELDS if before[field] != after[field])

    log = session.scalars(select(SitePiiPurgeLog)).one()
    assert sorted(log.fields) == changed
    assert sorted(log.fields) == ["contact_name", "mobile", "mobile_hash", "wechat_id"]
    assert log.subject_type == "application"
    assert log.subject_id == row.id
    assert log.subject_no == row.application_no
    assert log.reason == "retention_30d_synced"
    assert log.erasure_request_id is None
    assert log.purged_at == NOW
    assert log.purged_at.tzinfo is not None


def test_appointment_log_fields_equal_actual_changes(session, purge, make_appointment):
    row = make_appointment(visit_at=NOW - timedelta(days=400))
    before = {field: getattr(row, field) for field in APT_FIELDS}
    purge()
    session.expire_all()
    row = session.get(type(row), row.id)
    after = {field: getattr(row, field) for field in APT_FIELDS}
    changed = sorted(field for field in APT_FIELDS if before[field] != after[field])
    log = session.scalars(select(SitePiiPurgeLog)).one()
    assert sorted(log.fields) == changed
    assert log.subject_type == "appointment"
    assert log.subject_no == row.appointment_no
    assert log.reason == "retention_12m_appointment"


def test_every_purged_subject_has_exactly_one_log(session, purge, make_application, make_appointment):
    for _ in range(3):
        make_application(synced_to_lead_at=NOW - timedelta(days=40))
    make_application(synced_to_lead_at=NOW - timedelta(days=5))
    for _ in range(2):
        make_appointment(visit_at=NOW - timedelta(days=400))
    report = purge()
    assert report["applications"] == 3
    assert report["appointments"] == 2
    assert _log_count(session) == 5
    subject_keys = {(log.subject_type, log.subject_id) for log in session.scalars(select(SitePiiPurgeLog)).all()}
    assert len(subject_keys) == 5


def test_attachment_field_is_only_recorded_when_an_attachment_existed(
    session, storage, purge, make_application, make_attachment
):
    with_attachment = make_application(synced_to_lead_at=NOW - timedelta(days=31))
    make_attachment(with_attachment)
    without_attachment = make_application(synced_to_lead_at=NOW - timedelta(days=31))
    purge()
    session.expire_all()
    logs = {
        log.subject_no: sorted(log.fields)
        for log in session.scalars(select(SitePiiPurgeLog)).all()
    }
    assert "attachment_keys" in logs[with_attachment.application_no]
    assert "attachment_keys" not in logs[without_attachment.application_no]


def test_no_log_for_subject_within_retention(session, purge, make_application):
    make_application(synced_to_lead_at=NOW - timedelta(days=5))
    purge()
    assert _log_count(session) == 0


def test_admin_approve_writes_erasure_log_and_anonymises(session, client_factory, make_application):
    mobile = "13800000021"
    row = make_application(mobile=mobile, synced_to_lead_at=NOW - timedelta(days=3))
    sms = InMemorySmsCodeService()
    challenge = sms.issue(mobile)
    client = client_factory(sms_=sms)
    created = client.post(
        "/api/site/privacy/erasure-requests",
        json={"mobile": mobile, "code": challenge.code, "challenge_id": challenge.challenge_id},
    )
    assert created.status_code == 201
    request_no = created.json()["request_no"]

    response = client.post(
        f"/api/site-admin/privacy/erasure-requests/{created.json()['id']}/resolve",
        json={"action": "approve", "note": "已核验身份"},
        headers={"Authorization": "Bearer test-site-admin-token"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["request"]["status"] == "done"
    assert body["purged"][0]["subject_no"] == row.application_no
    session.expire_all()
    record = session.scalars(select(SitePrivacyErasureRequest)).one()
    assert record.request_no == request_no
    assert record.status == "done"
    assert record.resolved_by == "site-admin"
    assert session.get(SiteApplication, row.id).contact_name == "已匿名"
    log = session.scalars(select(SitePiiPurgeLog)).one()
    assert log.reason == "erasure_request"
    assert log.erasure_request_id == record.id
    assert log.subject_id == row.id
    assert sorted(log.fields) == ["contact_name", "mobile", "mobile_hash", "wechat_id"]


def test_admin_reject_writes_no_log_and_keeps_data(session, client_factory, make_application):
    mobile = "13800000022"
    row = make_application(mobile=mobile, synced_to_lead_at=NOW - timedelta(days=3))
    sms = InMemorySmsCodeService()
    challenge = sms.issue(mobile)
    client = client_factory(sms_=sms)
    created = client.post(
        "/api/site/privacy/erasure-requests",
        json={"mobile": mobile, "code": challenge.code, "challenge_id": challenge.challenge_id},
    )
    response = client.post(
        f"/api/site-admin/privacy/erasure-requests/{created.json()['id']}/resolve",
        json={"action": "reject", "note": "无法核验身份"},
        headers={"Authorization": "Bearer test-site-admin-token"},
    )
    assert response.status_code == 200
    assert response.json()["request"]["status"] == "rejected"
    assert _log_count(session) == 0
    session.expire_all()
    assert session.get(SiteApplication, row.id).contact_name == "张三"


def test_admin_list_requires_a_valid_token(client_factory):
    client = client_factory()
    assert client.get("/api/site-admin/privacy/erasure-requests").status_code == 401
    assert (
        client.get(
            "/api/site-admin/privacy/erasure-requests", headers={"Authorization": "Bearer wrong-token"}
        ).status_code
        == 403
    )
    ok = client.get(
        "/api/site-admin/privacy/erasure-requests", headers={"Authorization": "Bearer test-site-admin-token"}
    )
    assert ok.status_code == 200
    assert ok.json()["total"] == 0
    bad_filter = client.get(
        "/api/site-admin/privacy/erasure-requests?status=unknown",
        headers={"Authorization": "Bearer test-site-admin-token"},
    )
    assert bad_filter.status_code == 422


def test_resolving_twice_returns_conflict(session, client_factory, make_application):
    mobile = "13800000023"
    make_application(mobile=mobile, synced_to_lead_at=NOW - timedelta(days=3))
    sms = InMemorySmsCodeService()
    challenge = sms.issue(mobile)
    client = client_factory(sms_=sms)
    created = client.post(
        "/api/site/privacy/erasure-requests",
        json={"mobile": mobile, "code": challenge.code, "challenge_id": challenge.challenge_id},
    )
    url = f"/api/site-admin/privacy/erasure-requests/{created.json()['id']}/resolve"
    headers = {"Authorization": "Bearer test-site-admin-token"}
    assert client.post(url, json={"action": "approve"}, headers=headers).status_code == 200
    assert client.post(url, json={"action": "approve"}, headers=headers).status_code == 409


def test_member_scope_request_cannot_be_resolved(client_factory, make_application):
    mobile = "13800000024"
    make_application(mobile=mobile, synced_to_lead_at=NOW - timedelta(days=3))
    from app.pii.member_directory import MockMemberDirectory

    sms = InMemorySmsCodeService()
    challenge = sms.issue(mobile)
    client = client_factory(sms_=sms, members_=MockMemberDirectory({hash_mobile(mobile, PEPPER)}))
    created = client.post(
        "/api/site/privacy/erasure-requests",
        json={"mobile": mobile, "code": challenge.code, "challenge_id": challenge.challenge_id},
    )
    assert created.json()["status"] == "rejected"
    response = client.post(
        f"/api/site-admin/privacy/erasure-requests/{created.json()['id']}/resolve",
        json={"action": "approve"},
        headers={"Authorization": "Bearer test-site-admin-token"},
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "member_scope"

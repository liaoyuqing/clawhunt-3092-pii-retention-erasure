"""Insert fictional demo rows so the purge can be demonstrated from the command line."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import _bootstrap  # noqa: F401  (adds the repository root to sys.path)

from app.config import get_settings
from app.db import get_session_factory
from app.models import SiteApplication, SiteAppointment, SiteAttachment
from app.pii.hashing import hash_mobile

NOW = datetime.now(timezone.utc)
PEPPER = get_settings().pii_hash_pepper
ATTACHMENT_KEYS = ["demo/APP-DEMO-1/offer.pdf", "demo/APP-DEMO-1/plan.pdf"]


def main() -> int:
    session = get_session_factory()()
    try:
        synced_due = SiteApplication(
            application_no="APP-DEMO-1",
            contact_name="张三",
            mobile="13800001001",
            mobile_hash=hash_mobile("13800001001", PEPPER),
            wechat_id="wx_demo_1",
            industry_direction="智能制造",
            source="website",
            submitted_at=NOW - timedelta(days=45),
            lead_sync_status="synced",
            synced_to_lead_at=NOW - timedelta(days=40),
        )
        synced_recent = SiteApplication(
            application_no="APP-DEMO-2",
            contact_name="李四",
            mobile="13800001002",
            mobile_hash=hash_mobile("13800001002", PEPPER),
            wechat_id="wx_demo_2",
            industry_direction="数字经济",
            source="website",
            submitted_at=NOW - timedelta(days=12),
            lead_sync_status="synced",
            synced_to_lead_at=NOW - timedelta(days=10),
        )
        failed_stale = SiteApplication(
            application_no="APP-DEMO-3",
            contact_name="王五",
            mobile="13800001003",
            mobile_hash=hash_mobile("13800001003", PEPPER),
            wechat_id="wx_demo_3",
            industry_direction="生物医药",
            source="campaign",
            submitted_at=NOW - timedelta(days=420),
            lead_sync_status="failed",
        )
        visit_old = SiteAppointment(
            appointment_no="APT-DEMO-1",
            visitor_name="赵六",
            mobile="13900001001",
            mobile_hash=hash_mobile("13900001001", PEPPER),
            wechat_id="wx_visit_demo",
            industry_direction="新能源",
            source="website",
            visit_at=NOW - timedelta(days=400),
        )
        session.add_all([synced_due, synced_recent, failed_stale, visit_old])
        session.flush()
        for index, key in enumerate(ATTACHMENT_KEYS, start=1):
            session.add(
                SiteAttachment(
                    org_id=uuid.uuid4(),
                    application_id=synced_due.id,
                    object_key=key,
                    file_name=f"demo-{index}.pdf",
                    size_bytes=2048 * index,
                )
            )
        session.commit()
        print("seeded applications=3 appointments=1 attachments=2")
        print("attachment_keys=" + ",".join(ATTACHMENT_KEYS))
    finally:
        session.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

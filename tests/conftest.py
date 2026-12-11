"""Shared fixtures. Every test runs against PostgreSQL 16 in its own scratch schema."""
from __future__ import annotations

import itertools
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

TEST_URL = os.environ.get("TEST_DATABASE_URL", "").strip()
if not TEST_URL:
    raise RuntimeError(
        "TEST_DATABASE_URL is required, for example postgresql+psycopg://user:secret@db-host:5432/test_db"
    )
SCHEMA = os.environ.get("TEST_DB_SCHEMA", "pii3092_test").strip() or "pii3092_test"
os.environ["DATABASE_URL"] = TEST_URL
os.environ["APP_DB_SEARCH_PATH"] = SCHEMA
os.environ.setdefault("PII_HASH_PEPPER", "test-pepper-3092")
os.environ.setdefault("SITE_ADMIN_TOKEN", "test-site-admin-token")
os.environ.setdefault("PII_PURGE_SCHEDULER_ENABLED", "false")

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, select, text  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.db import get_session, make_engine  # noqa: E402
from app.models import SiteApplication, SiteAppointment, SiteAttachment  # noqa: E402
from app.pii.hashing import hash_mobile  # noqa: E402
from app.pii.member_directory import MockMemberDirectory, get_member_directory  # noqa: E402
from app.pii.retention import run_retention_purge  # noqa: E402
from app.pii.sms import InMemorySmsCodeService, get_sms_service  # noqa: E402
from app.pii.storage import MockObjectStorage, get_storage  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 11, 4, 0, tzinfo=timezone.utc)
PEPPER = os.environ["PII_HASH_PEPPER"]
TABLES = (
    "site_attachment",
    "site_pii_purge_log",
    "site_privacy_erasure_request",
    "site_application",
    "site_appointment",
)


@pytest.fixture(scope="session", autouse=True)
def schema():
    admin = create_engine(TEST_URL, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'DROP SCHEMA IF EXISTS "{SCHEMA}" CASCADE'))
        conn.execute(text(f'CREATE SCHEMA "{SCHEMA}"'))
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    config.set_main_option("sqlalchemy.url", TEST_URL.replace("%", "%%"))
    command.upgrade(config, "head")
    try:
        yield SCHEMA
    finally:
        with admin.connect() as conn:
            conn.execute(text(f'DROP SCHEMA IF EXISTS "{SCHEMA}" CASCADE'))
        admin.dispose()


@pytest.fixture(scope="session")
def engine(schema):
    eng = make_engine(TEST_URL, schema)
    try:
        yield eng
    finally:
        eng.dispose()


@pytest.fixture(scope="session")
def session_factory(engine):
    return sessionmaker(bind=engine, expire_on_commit=False)


@pytest.fixture(autouse=True)
def clean(engine):
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE TABLE " + ", ".join(TABLES) + " CASCADE"))
    yield


@pytest.fixture
def session(session_factory):
    db = session_factory()
    try:
        yield db
    finally:
        db.rollback()
        db.close()


@pytest.fixture
def storage():
    return MockObjectStorage()


@pytest.fixture
def sms():
    return InMemorySmsCodeService()


@pytest.fixture
def members():
    return MockMemberDirectory()


@pytest.fixture
def make_application(session):
    counter = itertools.count(1)

    def _make(**overrides):
        number = next(counter)
        mobile = overrides.pop("mobile", f"138000000{number % 100:03d}")
        defaults = dict(
            application_no=f"APP2026{number:04d}",
            contact_name="张三",
            mobile=mobile,
            mobile_hash=hash_mobile(mobile, PEPPER),
            wechat_id="wx_test_001",
            industry_direction="智能制造",
            source="website",
            submitted_at=NOW - timedelta(days=40),
            lead_sync_status="synced",
            synced_to_lead_at=NOW - timedelta(days=31),
        )
        defaults.update(overrides)
        row = SiteApplication(**defaults)
        session.add(row)
        session.commit()
        return row

    return _make


@pytest.fixture
def make_appointment(session):
    counter = itertools.count(1)

    def _make(**overrides):
        number = next(counter)
        mobile = overrides.pop("mobile", f"139000000{number % 100:03d}")
        defaults = dict(
            appointment_no=f"APT2026{number:04d}",
            visitor_name="李四",
            mobile=mobile,
            mobile_hash=hash_mobile(mobile, PEPPER),
            wechat_id="wx_visit_001",
            industry_direction="数字经济",
            source="website",
            visit_at=NOW - timedelta(days=400),
        )
        defaults.update(overrides)
        row = SiteAppointment(**defaults)
        session.add(row)
        session.commit()
        return row

    return _make


@pytest.fixture
def make_attachment(session, storage):
    counter = itertools.count(1)

    def _make(application, object_key=None):
        number = next(counter)
        key = object_key or f"site/{application.application_no}/attachment-{number}.pdf"
        storage.put(key)
        row = SiteAttachment(
            org_id=application.org_id,
            application_id=application.id,
            object_key=key,
            file_name=f"attachment-{number}.pdf",
            size_bytes=1024 * number,
        )
        session.add(row)
        session.commit()
        return row

    return _make


@pytest.fixture
def purge(session, storage):
    def _run(now=NOW):
        return run_retention_purge(session, storage, now=now, settings=get_settings())

    return _run


@pytest.fixture
def client_factory(session_factory, storage, sms, members):
    clients = []

    def _make(storage_=None, sms_=None, members_=None):
        from app.main import create_app

        app = create_app()

        def _session():
            db = session_factory()
            try:
                yield db
                db.commit()
            except Exception:
                db.rollback()
                raise
            finally:
                db.close()

        app.dependency_overrides[get_session] = _session
        app.dependency_overrides[get_storage] = lambda: storage_ or storage
        app.dependency_overrides[get_sms_service] = lambda: sms_ or sms
        app.dependency_overrides[get_member_directory] = lambda: members_ or members
        client = TestClient(app)
        clients.append(client)
        return client

    yield _make
    for client in clients:
        client.close()


def count(session, model) -> int:
    return len(session.scalars(select(model)).all())

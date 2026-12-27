import json
from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.database import Base, make_engine
from app.main import create_app
from app.models import AppNotification, Article, Source, SchedulerState
from app.scheduler import claim, release, run_due, slot_at, refresh_current_briefing, JOB


def test_indian_two_hour_slots():
    stamp = datetime(2026, 12, 27, 6, 40, tzinfo=timezone.utc)
    assert slot_at(stamp) == datetime(2026, 12, 27, 6, 30, tzinfo=timezone.utc)
    assert slot_at(stamp - timedelta(minutes=20)) == datetime(2026, 12, 27, 4, 30, tzinfo=timezone.utc)


def test_local_digest_and_no_duplicate(tmp_path):
    db = make_engine("sqlite:///" + (tmp_path / "test.db").as_posix())
    Base.metadata.create_all(db)
    now = datetime(2026, 12, 27, 6, 40, tzinfo=timezone.utc)
    with Session(db) as session:
        source = Source(name="Test", website_url="https://example.in", adapter_type="rss", source_kind="publisher")
        session.add(source)
        session.flush()
        for i in range(7):
            session.add(Article(source_id=source.id, title=f"Article {i}", original_url=f"https://example.in/{i}",
                canonical_url_hash=f"{i:064x}", published_at=now - timedelta(minutes=i),
                relevance_score=90-i, ai_summary=f"Summary {i}"))
        session.commit()
    calls = []
    def collect(**kwargs):
        calls.append(kwargs)
        return {"status": "completed"}
    first = run_due(db, lambda: now, collect)
    assert first["status"] == "created" and first["article_count"] == 5
    assert run_due(db, lambda: now, collect)["status"] == "not_due"
    assert len(calls) == 1
    with Session(db) as session:
        notice = session.scalar(select(AppNotification))
        items = json.loads(notice.payload_json)
        assert [a["relevance_score"] for a in items] == [90, 89, 88, 87, 86]
        assert all(a["url"] and a["summary"] for a in items)
        assert session.scalar(select(func.count()).select_from(AppNotification)) == 1
    with TestClient(create_app(db)) as client:
        assert client.get("/api/v1/scheduler/status").json()["interval_seconds"] == 7200
        notices = client.get("/api/v1/notifications").json()
        assert len(notices[0]["articles"]) == 5
        assert client.post(f'/api/v1/notifications/{notices[0]["id"]}/read').status_code == 200
        assert client.get("/api/v1/notifications").json()[0]["read_at"]
        assert client.post("/api/v1/notifications/999/read").status_code == 404
    db.dispose()


def test_lease_failure_and_recovery(tmp_path):
    db = make_engine("sqlite:///" + (tmp_path / "test.db").as_posix())
    Base.metadata.create_all(db)
    now = datetime(2026, 12, 27, 6, 40, tzinfo=timezone.utc)
    assert claim(db, now, "first")
    assert claim(db, now, "second") is None
    release(db, "first")
    def fail(**kwargs):
        return {"status": "failed"}
    try:
        run_due(db, lambda: now, fail)
        assert False, "Expected failed collection"
    except RuntimeError:
        pass
    with Session(db) as session:
        state = session.scalar(select(SchedulerState).where(SchedulerState.job_name == JOB))
        assert state.worker_id is None and state.lease_expires_at is None
    assert run_due(db, lambda: now, lambda **kw: {"status": "completed"})["article_count"] == 0
    db.dispose()


def test_next_slot_and_missed_intervals(tmp_path):
    db = make_engine("sqlite:///" + (tmp_path / "test.db").as_posix())
    Base.metadata.create_all(db)
    now = datetime(2026, 12, 27, 6, 40, tzinfo=timezone.utc)
    collect = lambda **kw: {"status": "completed"}
    assert run_due(db, lambda: now, collect)["status"] == "created"
    assert run_due(db, lambda: now + timedelta(hours=1), collect)["status"] == "not_due"
    assert run_due(db, lambda: now + timedelta(hours=2), collect)["status"] == "created"
    assert run_due(db, lambda: now + timedelta(days=2), collect)["status"] == "created"
    with Session(db) as session:
        assert session.scalar(select(func.count()).select_from(AppNotification)) == 3
        state = session.scalar(select(SchedulerState).where(SchedulerState.job_name == JOB))
        assert state.next_run_at == slot_at(now + timedelta(days=2)) + timedelta(hours=2)
    db.dispose()


def test_refresh_current_briefing(tmp_path):
    db = make_engine("sqlite:///" + (tmp_path / "test.db").as_posix())
    Base.metadata.create_all(db)
    now = datetime(2026, 12, 27, 6, 40, tzinfo=timezone.utc)
    assert refresh_current_briefing(db, now)["status"] == "not_found"
    run_due(db, lambda: now, lambda **kw: {"status": "completed"})
    with Session(db) as session:
        source = Source(name="Test", website_url="https://example.in", adapter_type="rss", source_kind="publisher")
        session.add(source)
        session.flush()
        session.add(Article(source_id=source.id, title="Indian wheat update", original_url="https://example.in/wheat",
            canonical_url_hash="c" * 64, published_at=now, relevance_score=90, ai_summary="A summary."))
        session.commit()
    assert refresh_current_briefing(db, now)["article_count"] == 1
    assert refresh_current_briefing(db, now)["status"] == "unchanged"
    with Session(db) as session:
        assert session.scalar(select(func.count()).select_from(AppNotification)) == 1
    db.dispose()

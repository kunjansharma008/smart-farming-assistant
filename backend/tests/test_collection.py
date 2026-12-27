from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
import httpx
from fastapi.testclient import TestClient
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.database import Base, make_engine, utc_now
from app.collectors.pipeline import canonical_url, parse_rss, within_window, parse_pib
from app.collectors import runner
from app.main import create_app
from app.models import Article, CollectionRun, SourceRun


def rss(items):
    entries = "".join(
        f"<item><title>{title}</title><link>{url}</link>"
        f"<description>Indian agriculture news</description><pubDate>{date}</pubDate></item>"
        for title, url, date in items
    )
    return f"<rss version='2.0'><channel><title>Test</title>{entries}</channel></rss>".encode()


def test_window_and_url():
    now = datetime(2026, 12, 27, 6, tzinfo=timezone.utc)
    assert within_window(now - timedelta(hours=24), now)
    assert not within_window(now - timedelta(hours=24, seconds=1), now)
    assert not within_window(now + timedelta(seconds=1), now)
    assert not within_window(None, now)
    assert canonical_url("https://example.in/story?id=4&utm_source=rss#x", "example.in") == "https://example.in/story?id=4"
    assert canonical_url("https://example.in.evil.org/story", "example.in") is None


def test_rss_filters():
    now = utc_now()
    data = rss([
        ("Indian wheat update", "https://example.in/one", format_datetime(now - timedelta(hours=1))),
        ("Old wheat update", "https://example.in/two", format_datetime(now - timedelta(hours=25))),
        ("Future wheat update", "https://example.in/three", format_datetime(now + timedelta(hours=1))),
        ("No timestamp", "https://example.in/four", ""),
        ("Wrong domain", "https://other.in/five", format_datetime(now)),
    ])
    items, stats = parse_rss(data, "example.in", now)
    assert len(items) == 1
    assert stats["outside_window"] == 2
    assert stats["missing_time"] == 1
    assert stats["invalid"] == 1


def test_publisher_metadata_resolves_ambiguous_india_reference():
    now = utc_now()
    date = format_datetime(now - timedelta(hours=1))
    data = (f"<rss version='2.0'><channel><title>Test</title><item>"
            f"<title>Wheat sowing falls</title><link>https://example.in/wheat</link>"
            f"<description>Crop acreage fell.</description><pubDate>{date}</pubDate>"
            f"</item></channel></rss>").encode()
    rejected, _ = parse_rss(data, "example.in", now)
    accepted, stats = parse_rss(data, "example.in", now,
        verify_context=lambda url: "Wheat acreage in India fell this season.")
    assert not rejected
    assert len(accepted) == 1 and stats["context_verified"] == 1
    assert "India" in accepted[0].relevance_context
    rejected, _ = parse_rss(data, "example.in", now, verify_context=lambda url: "Wheat in France.")
    assert not rejected


def test_pib_date_only_is_not_assumed_precise():
    data = b"<ul><h3>Ministry of Agriculture &amp; Farmers Welfare</h3><li><a href='/x'>News</a> Posted on: 26 Dec 2026</li><h3>Other</h3></ul>"
    items, stats = parse_pib(data, "pib.gov.in", utc_now())
    assert items == []
    assert stats["missing_time"] == 1


def test_collection_dedup_and_api(tmp_path, monkeypatch):
    db = make_engine("sqlite:///" + (tmp_path / "test.db").as_posix())
    Base.metadata.create_all(db)
    monkeypatch.setattr(runner, "SOURCES", [
        dict(name="Test", website_url="https://example.in/", feed_url="https://example.in/feed",
             adapter_type="rss", source_kind="publisher", domain="example.in")
    ])
    date = format_datetime(utc_now() - timedelta(hours=1))
    data = rss([("Indian wheat prices", "https://example.in/story?utm_source=rss", date)])
    with httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, content=data))) as client:
        first = runner.collect(db, client)
        second = runner.collect(db, client)
    assert first["inserted_count"] == 1
    assert second["inserted_count"] == 0
    assert second["duplicate_count"] == 1
    with Session(db) as session:
        assert session.scalar(select(func.count()).select_from(Article)) == 1
        assert session.scalar(select(func.count()).select_from(CollectionRun)) == 2
        assert session.scalar(select(func.count()).select_from(SourceRun)) == 2
    with TestClient(create_app(db)) as client:
        response = client.get("/api/v1/articles", params={"q": "wheat", "category": "markets"})
        assert response.status_code == 200
        assert response.json()["items"][0]["original_url"] == "https://example.in/story"
        assert client.get("/api/v1/articles?limit=101").status_code == 422
    db.dispose()


def test_source_failure_does_not_stop_other_sources(tmp_path, monkeypatch):
    db = make_engine("sqlite:///" + (tmp_path / "test.db").as_posix())
    Base.metadata.create_all(db)
    monkeypatch.setattr(runner, "SOURCES", [
        dict(name="Fail", website_url="https://example.in/", feed_url="https://example.in/fail",
             adapter_type="rss", source_kind="publisher", domain="example.in"),
        dict(name="Good", website_url="https://example.in/", feed_url="https://example.in/good",
             adapter_type="rss", source_kind="publisher", domain="example.in")
    ])
    data = rss([("Indian wheat", "https://example.in/story", format_datetime(utc_now() - timedelta(minutes=1)))])
    def respond(request):
        return httpx.Response(503) if request.url.path == "/fail" else httpx.Response(200, content=data)
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        report = runner.collect(db, client)
    assert report["status"] == "partial"
    assert report["failed_source_count"] == 1
    assert report["inserted_count"] == 1
    db.dispose()

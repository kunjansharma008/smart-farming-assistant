from datetime import datetime, timedelta, timezone
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select
from sqlalchemy.orm import Session
from app.database import Base, make_engine
from app.main import create_app
from app.models import Source, Article, Category, ArticleCategory


@pytest.fixture
def db(tmp_path):
    engine = make_engine("sqlite:///" + (tmp_path / "test.db").as_posix())
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


def test_tables_exist(db):
    assert set(inspect(db).get_table_names()) == {
        "sources", "articles", "categories", "article_categories",
        "collection_runs", "source_runs", "scheduler_state", "stories", "app_notifications"
    }


def test_health_and_empty_sources(db):
    with TestClient(create_app(db)) as client:
        response = client.get("/api/v1/health")
        assert response.status_code == 200
        assert response.json()["database"] == "connected"
        assert client.get("/api/v1/sources").json() == []


def test_source_api_and_article_round_trip(db):
    stamp = datetime(2026, 1, 1, 12, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    with Session(db) as session:
        source = Source(name="PIB", website_url="https://pib.gov.in",
                        adapter_type="html", source_kind="official")
        category = Category(name="Policy", slug="policy")
        session.add_all([source, category])
        session.flush()
        article = Article(source_id=source.id, title="Test headline",
                          original_url="https://pib.gov.in/example",
                          canonical_url_hash="a" * 64, published_at=stamp)
        session.add(article)
        session.flush()
        session.add(ArticleCategory(article_id=article.id, category_id=category.id, is_primary=True))
        session.commit()
    with Session(db) as session:
        result = session.scalar(select(Article))
        assert result.published_at == stamp.astimezone(timezone.utc)
    with TestClient(create_app(db)) as client:
        assert client.get("/api/v1/sources").json()[0]["name"] == "PIB"


def test_duplicate_url_hash_rejected(db):
    from sqlalchemy.exc import IntegrityError
    with Session(db) as session:
        source = Source(name="Test", website_url="https://example.org",
                        adapter_type="rss", source_kind="publisher")
        session.add(source)
        session.flush()
        for title in ("One", "Two"):
            session.add(Article(source_id=source.id, title=title,
                                original_url="https://example.org/a", canonical_url_hash="b" * 64))
        with pytest.raises(IntegrityError):
            session.commit()

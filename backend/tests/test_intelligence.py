from datetime import timedelta
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import Base, make_engine, utc_now
from app.main import create_app
from app.models import Article, Source
from app.processing import process_articles, relevance, summarize, story_similarity, tfidf


def test_relevance_rewards_specific_indian_farming_and_penalizes_noise():
    high, reason = relevance("Punjab wheat sowing falls as monsoon rains weaken", "")
    low, _ = relevance("Celebrity buys a farmhouse in India", "")
    assert high >= 75 and low < 55
    assert "India in headline" in reason


def test_summary_is_grounded_and_bounded():
    excerpt = "Punjab wheat sowing fell this season. Farmers reported lower rainfall during sowing."
    summary, basis = summarize("Punjab wheat sowing falls", excerpt)
    assert summary in excerpt
    assert len(summary.split()) <= 25
    assert basis == "feed_excerpt"
    assert summarize("Headline only", "") == (None, "unavailable")
    long, _ = summarize("Wheat", " ".join(["wheat"] * 40))
    assert len(long.split()) == 25 and long.endswith("…")


def test_distant_stories_do_not_match():
    now = utc_now()
    a = Article(published_at=now)
    b = Article(published_at=now - timedelta(hours=49))
    vectors = tfidf(["Punjab wheat sowing falls", "Punjab wheat sowing falls"])
    assert story_similarity(a, b, *vectors) == 0


def test_grouping_ranking_and_api(tmp_path):
    db = make_engine("sqlite:///" + (tmp_path / "test.db").as_posix())
    Base.metadata.create_all(db)
    now = utc_now()
    with Session(db) as session:
        sources = [Source(name=n, website_url="https://example.in", adapter_type="rss",
                          source_kind="publisher") for n in ("A", "B")]
        session.add_all(sources)
        session.flush()
        titles = ["Punjab wheat sowing falls as winter rains weaken",
                  "Punjab wheat sowing falls as winter rains weaken further",
                  "India announces new dairy insurance scheme",
                  "Celebrity buys a farmhouse in India"]
        for i, title in enumerate(titles):
            session.add(Article(source_id=sources[i % 2].id, title=title,
                original_url=f"https://example.in/{i}", canonical_url_hash=f"{i:064x}",
                published_at=now - timedelta(minutes=10-i),
                analysis_excerpt=title + ". The agriculture department issued an update."))
        session.commit()
    result = process_articles(db)
    assert result["processed"] == 4
    assert result["grouped_articles"] == 1
    assert result["low"] == 1
    with Session(db) as session:
        rows = list(session.scalars(select(Article).order_by(Article.id)))
        assert rows[0].story_id == rows[1].story_id
        assert rows[0].story_id != rows[2].story_id
        assert rows[1].story_match_score >= 62
        story_id = rows[0].story_id
    assert process_articles(db)["grouped_articles"] == 1
    with TestClient(create_app(db)) as client:
        grouped = client.get("/api/v1/articles").json()["items"]
        ungrouped = client.get("/api/v1/articles?group_stories=false").json()["items"]
        assert len(grouped) == 2 and len(ungrouped) == 3
        assert grouped[0]["relevance_score"] >= grouped[1]["relevance_score"]
        assert len(client.get(f"/api/v1/stories/{story_id}").json()["items"]) == 2
        assert client.get("/api/v1/stories/99999").status_code == 404
        assert len(client.get("/api/v1/articles?min_relevance=0&group_stories=false").json()["items"]) == 4
    db.dispose()

"""Populate an isolated browser-test database. Never run against the app database."""
import os
from datetime import timedelta

if not os.environ.get("FARM_E2E_DATABASE"):
    raise SystemExit("FARM_E2E_DATABASE must point to a disposable test database")
os.environ["FARM_DATABASE_URL"] = "sqlite:///" + os.environ["FARM_E2E_DATABASE"].replace("\\", "/")
from app.database import Base, engine, utc_now
from app.models import Article, Source
from app.scheduler import run_due
from sqlalchemy.orm import Session

Base.metadata.create_all(engine)
now = utc_now()
with Session(engine) as session:
    source = Source(name="E2E fixture", website_url="https://example.in",
                    adapter_type="rss", source_kind="publisher")
    session.add(source)
    session.flush()
    for i in range(6):
        session.add(Article(source_id=source.id, title=f"Test agriculture article {i + 1}",
            original_url=f"https://example.in/article/{i + 1}", canonical_url_hash=f"{i + 1:064x}",
            published_at=now - timedelta(minutes=i + 1), relevance_score=95-i,
            ai_summary=f"Test extractive summary {i + 1}.", summary_method="textrank-extractive-v1"))
    session.commit()
run_due(engine, lambda: now, lambda **kwargs: {"status": "completed"})

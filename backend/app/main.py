from datetime import timedelta
from contextlib import asynccontextmanager
import json
import logging
import threading
from typing import Literal
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session
from .config import settings, ROOT
from .database import engine, utc_now
from .models import AppNotification, Article, ArticleCategory, Category, SchedulerState, Source
from .processing import MIN_RELEVANCE
from .scheduler import JOB, INTERVAL, run_due


@asynccontextmanager
async def lifespan(app):
    stop = threading.Event()
    worker = None
    if settings.hosted_scheduler:
        def schedule_loop():
            while not stop.is_set():
                try:
                    run_due()
                except Exception:
                    logging.exception("Hosted news collection failed")
                stop.wait(30)
        worker = threading.Thread(target=schedule_loop, name="news-scheduler", daemon=True)
        worker.start()
    try:
        yield
    finally:
        stop.set()
        if worker:
            worker.join(timeout=10)


def create_app(db_engine=None):
    db_engine = db_engine if db_engine is not None else engine
    app = FastAPI(title=settings.app_name, version=settings.version, lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=[settings.frontend_origin],
                       allow_methods=["GET", "POST"], allow_headers=["*"])

    @app.get("/api/v1/health")
    def health():
        try:
            with db_engine.connect() as connection:
                connection.execute(text("SELECT 1"))
            return {"status": "ok", "database": "connected", "version": settings.version}
        except Exception as exc:
            raise HTTPException(status_code=503, detail="Database unavailable") from exc

    @app.get("/api/v1/sources")
    def sources():
        with Session(db_engine) as session:
            rows = session.scalars(select(Source).order_by(Source.name)).all()
            return [{"id": s.id, "name": s.name, "website_url": s.website_url,
                     "source_kind": s.source_kind, "enabled": s.enabled} for s in rows]

    @app.get("/api/v1/articles")
    def articles(q: str = Query("", max_length=200), category: str | None = None,
                 source_id: int | None = None, limit: int = Query(20, ge=1, le=100),
                 offset: int = Query(0, ge=0), sort: Literal["relevance", "latest"] = "relevance",
                 group_stories: bool = True, min_relevance: int = Query(MIN_RELEVANCE, ge=0, le=100)):
        now = utc_now()
        statement = select(Article, Source.name).join(Source, Article.source_id == Source.id).where(
            Article.is_active.is_(True), Article.published_at >= now - timedelta(hours=24),
            Article.published_at <= now, Article.relevance_score >= min_relevance)
        if q:
            statement = statement.where(Article.title.icontains(q, autoescape=True))
        if source_id is not None:
            statement = statement.where(Article.source_id == source_id)
        if category:
            statement = statement.where(Article.id.in_(
                select(ArticleCategory.article_id).join(Category).where(Category.slug == category)))
        ordering = ([Article.relevance_score.desc(), Article.published_at.desc(), Article.id.desc()]
                    if sort == "relevance" else [Article.published_at.desc(), Article.id.desc()])
        if group_stories:
            ranked = statement.with_only_columns(
                Article.id.label("article_id"),
                func.row_number().over(partition_by=func.coalesce(Article.story_id, -Article.id),
                                       order_by=ordering).label("position")
            ).subquery()
            statement = statement.where(Article.id.in_(select(ranked.c.article_id).where(ranked.c.position == 1)))
        statement = statement.order_by(*ordering).limit(limit).offset(offset)
        with Session(db_engine) as session:
            rows = session.execute(statement).all()
            ids = [article.id for article, _ in rows]
            tags = {}
            if ids:
                for aid, slug in session.execute(select(ArticleCategory.article_id, Category.slug)
                        .join(Category).where(ArticleCategory.article_id.in_(ids))):
                    tags.setdefault(aid, []).append(slug)
            return {"items": [{"id": a.id, "title": a.title, "summary": a.summary,
                               "ai_summary": a.ai_summary, "summary_method": a.summary_method,
                               "summary_basis": a.summary_basis, "relevance_score": a.relevance_score,
                               "relevance_reason": a.relevance_reason, "story_id": a.story_id,
                               "original_url": a.original_url, "published_at": a.published_at,
                               "source": name, "categories": tags.get(a.id, [])}
                              for a, name in rows], "limit": limit, "offset": offset}

    @app.get("/api/v1/stories/{story_id}")
    def story_articles(story_id: int):
        now = utc_now()
        with Session(db_engine) as session:
            rows = session.execute(select(Article, Source.name).join(Source, Article.source_id == Source.id)
                .where(Article.story_id == story_id, Article.is_active.is_(True),
                       Article.published_at >= now - timedelta(hours=24), Article.published_at <= now)
                .order_by(Article.published_at.desc())).all()
            if not rows:
                raise HTTPException(status_code=404, detail="No recent articles for this story")
            return {"story_id": story_id, "items": [
                {"id": a.id, "title": a.title, "source": name, "original_url": a.original_url,
                 "published_at": a.published_at, "match_score": a.story_match_score}
                for a, name in rows]}

    @app.get("/api/v1/scheduler/status")
    def scheduler_status():
        with Session(db_engine) as session:
            state = session.scalar(select(SchedulerState).where(SchedulerState.job_name == JOB))
            return {"interval_seconds": INTERVAL, "next_run_at": state.next_run_at if state else None,
                    "collecting": bool(state and state.lease_expires_at and state.lease_expires_at > utc_now())}

    @app.get("/api/v1/notifications")
    def notifications(limit: int = Query(20, ge=1, le=100)):
        with Session(db_engine) as session:
            rows = session.scalars(select(AppNotification).order_by(AppNotification.created_at.desc()).limit(limit))
            return [{"id": n.id, "title": n.title, "scheduled_for": n.scheduled_for,
                     "created_at": n.created_at, "read_at": n.read_at,
                     "articles": json.loads(n.payload_json)} for n in rows]

    @app.post("/api/v1/notifications/{notification_id}/read")
    def read_notification(notification_id: int):
        with Session(db_engine) as session:
            notice = session.get(AppNotification, notification_id)
            if not notice:
                raise HTTPException(status_code=404, detail="Notification not found")
            notice.read_at = notice.read_at or utc_now()
            session.commit()
            return {"id": notice.id, "read_at": notice.read_at}
    dashboard = ROOT / "frontend" / "dist"
    if (dashboard / "index.html").is_file():
        app.mount("/", StaticFiles(directory=dashboard, html=True), name="dashboard")
    return app


app = create_app()

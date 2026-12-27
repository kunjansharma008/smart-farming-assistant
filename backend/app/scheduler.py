"""Persistent local two-hour schedule and in-app news briefings."""
import json
import logging
import threading
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import engine, utc_now
from app.models import AppNotification, Article, SchedulerState, Source
from app.processing import MIN_RELEVANCE

INTERVAL = 7200
LEASE = timedelta(minutes=15)
JOB = "agriculture-news"


def slot_at(stamp):
    """Even-hour boundaries in India (UTC+05:30), expressed in UTC."""
    seconds = stamp.timestamp()
    return datetime.fromtimestamp(((seconds - 1800) // INTERVAL) * INTERVAL + 1800, timezone.utc)


def ensure_state(db, stamp):
    with Session(db) as session:
        if session.scalar(select(SchedulerState).where(SchedulerState.job_name == JOB)):
            return
        session.add(SchedulerState(job_name=JOB, interval_seconds=INTERVAL, next_run_at=slot_at(stamp)))
        try:
            session.commit()
        except IntegrityError:
            session.rollback()


def claim(db, stamp, owner):
    ensure_state(db, stamp)
    with Session(db) as session:
        result = session.execute(update(SchedulerState).where(
            SchedulerState.job_name == JOB, SchedulerState.next_run_at <= stamp,
            or_(SchedulerState.lease_expires_at.is_(None), SchedulerState.lease_expires_at <= stamp)
        ).values(worker_id=owner, lease_expires_at=stamp + LEASE, next_run_at=slot_at(stamp)))
        session.commit()
        return slot_at(stamp) if result.rowcount == 1 else None


def renew(db, owner):
    with Session(db) as session:
        session.execute(update(SchedulerState).where(SchedulerState.job_name == JOB,
            SchedulerState.worker_id == owner).values(lease_expires_at=utc_now() + LEASE))
        session.commit()


def release(db, owner):
    with Session(db) as session:
        session.execute(update(SchedulerState).where(SchedulerState.job_name == JOB,
            SchedulerState.worker_id == owner).values(worker_id=None, lease_expires_at=None))
        session.commit()


def top_articles(session, stamp, limit=5):
    rows = session.execute(select(Article, Source.name).join(Source, Article.source_id == Source.id)
        .where(Article.is_active.is_(True), Article.published_at >= stamp - timedelta(hours=24),
               Article.published_at <= stamp, Article.relevance_score >= MIN_RELEVANCE,
               Article.ai_summary.is_not(None), Article.ai_summary != "")
        .order_by(Article.relevance_score.desc(), Article.published_at.desc(), Article.id.desc())).all()
    result, seen = [], set()
    for article, source in rows:
        key = ("story", article.story_id) if article.story_id is not None else ("article", article.id)
        if key in seen:
            continue
        seen.add(key)
        result.append(dict(id=article.id, title=article.title, source=source,
                           url=article.original_url, published_at=article.published_at.isoformat(),
                           summary=article.ai_summary,
                           summary_method=article.summary_method or "extractive",
                           relevance_score=article.relevance_score))
        if len(result) == limit:
            break
    return result


def run_due(db=engine, clock=utc_now, collector=None):
    owner = str(uuid.uuid4())
    slot = claim(db, clock(), owner)
    if slot is None:
        return {"status": "not_due"}
    stop = threading.Event()
    def heartbeat():
        while not stop.wait(60):
            try:
                renew(db, owner)
            except Exception:
                logging.exception("Could not renew scheduler lease")
    thread = threading.Thread(target=heartbeat, daemon=True)
    thread.start()
    try:
        with Session(db) as session:
            existing = session.scalar(select(AppNotification).where(AppNotification.scheduled_for == slot))
            if existing:
                release(db, owner)
                return {"status": "already_created"}
        if collector is None:
            from app.collectors.runner import collect
            collector = collect
        report = collector(db_engine=db, trigger_type="scheduled", scheduled_for=slot)
        if report["status"] == "failed":
            raise RuntimeError("All sources failed; collection will be retried")
        stamp = clock()
        with Session(db) as session:
            state = session.scalar(select(SchedulerState).where(SchedulerState.job_name == JOB))
            if state.worker_id != owner:
                raise RuntimeError("Scheduler lease was lost")
            articles = top_articles(session, stamp)
            notice = AppNotification(scheduled_for=slot, run_id=report.get("run_id"),
                title="Agriculture news briefing", payload_json=json.dumps(articles, ensure_ascii=False),
                article_count=len(articles), created_at=stamp)
            session.add(notice)
            state.next_run_at = slot + timedelta(seconds=INTERVAL)
            state.worker_id = None
            state.lease_expires_at = None
            session.commit()
            return {"status": "created", "notification_id": notice.id, "article_count": len(articles),
                    "scheduled_for": slot.isoformat(), "collection_status": report["status"]}
    finally:
        stop.set()
        thread.join(timeout=5)
        release(db, owner)


def refresh_current_briefing(db=engine, stamp=None):
    """Refresh this slot's local briefing after a collector correction."""
    stamp = stamp or utc_now()
    with Session(db) as session:
        notice = session.scalar(select(AppNotification).where(AppNotification.scheduled_for == slot_at(stamp)))
        if notice is None:
            return {"status": "not_found"}
        articles = top_articles(session, stamp)
        payload = json.dumps(articles, ensure_ascii=False)
        if notice.payload_json != payload:
            notice.payload_json = payload
            notice.article_count = len(articles)
            notice.read_at = None
            session.commit()
            return {"status": "updated", "notification_id": notice.id, "article_count": len(articles)}
        return {"status": "unchanged", "notification_id": notice.id, "article_count": len(articles)}


def main():
    import argparse
    parser = argparse.ArgumentParser(description="Run the local news schedule")
    parser.add_argument("--refresh-current", action="store_true", help="Refresh the current local briefing")
    args = parser.parse_args()
    from app.config import ROOT
    (ROOT / "data").mkdir(exist_ok=True)
    logging.basicConfig(filename=ROOT / "data" / "scheduler.log", level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    try:
        result = refresh_current_briefing() if args.refresh_current else run_due()
        logging.info("Scheduler result: %s", result)
    except Exception:
        logging.exception("Scheduled collection failed")
        raise SystemExit(1)


if __name__ == "__main__":
    main()

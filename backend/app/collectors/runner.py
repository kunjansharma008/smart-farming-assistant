"""Run one collection cycle with: python -m app.collectors.runner"""
import json
from datetime import timedelta
from urllib.parse import urlsplit

import httpx
from bs4 import BeautifulSoup
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import engine, utc_now
from app.models import Article, ArticleCategory, Category, CollectionRun, Source, SourceRun
from .pipeline import canonical_url, parse_pib, parse_rss, plain_text
from .sources import SOURCES


def seed_sources(session):
    for config in SOURCES:
        source = session.scalar(select(Source).where(Source.name == config["name"]))
        fields = {k: v for k, v in config.items() if k != "domain"}
        if source is None:
            session.add(Source(**fields))
        else:
            for key, value in fields.items():
                setattr(source, key, value)
    session.commit()


def fetch_feed(client, config):
    response = client.get(config["feed_url"])
    response.raise_for_status()
    host = (urlsplit(str(response.url)).hostname or "").lower()
    domain = config["domain"]
    if host != domain and not host.endswith("." + domain):
        raise ValueError("Feed redirected outside the publisher domain")
    if len(response.content) > 5_000_000:
        raise ValueError("Feed exceeds size limit")
    return response.content


def fetch_context(client, url, domain):
    """Use public publisher metadata to resolve ambiguous India references."""
    try:
        with client.stream("GET", url, timeout=8) as response:
            response.raise_for_status()
            if not canonical_url(str(response.url), domain):
                return ""
            chunks, size = [], 0
            for chunk in response.iter_bytes():
                chunks.append(chunk)
                size += len(chunk)
                if size >= 1_000_000:
                    break
        soup = BeautifulSoup(b"".join(chunks), "html.parser")
        return plain_text(" ".join(tag.get("content", "") for tag in soup.select(
            'meta[property="og:description"], meta[name="description"]')))[:300]
    except (httpx.HTTPError, ValueError):
        return ""


def collect(db_engine=engine, client=None, trigger_type="manual", scheduled_for=None):
    own_client = client is None
    if own_client:
        client = httpx.Client(timeout=25, follow_redirects=True,
                              headers={"User-Agent": "Mozilla/5.0 SmartFarmingAssistant/1.0"})
    cutoff_time = utc_now()
    report = {"window_start": (cutoff_time - timedelta(hours=24)).isoformat(),
              "window_end": cutoff_time.isoformat(), "sources": []}
    try:
        with Session(db_engine) as session:
            seed_sources(session)
            run = None
            if scheduled_for is not None:
                run = session.scalar(select(CollectionRun).where(
                    CollectionRun.trigger_type == trigger_type, CollectionRun.scheduled_for == scheduled_for))
            if run is None:
                run = CollectionRun(trigger_type=trigger_type, scheduled_for=scheduled_for,
                                    status="running", started_at=cutoff_time)
                session.add(run)
            else:
                run.status = "running"
                run.started_at = cutoff_time
                run.completed_at = None
            session.commit()
            run_id = run.id
        totals = dict(fetched_count=0, inserted_count=0, duplicate_count=0, failed_source_count=0)
        for config in SOURCES:
            with Session(db_engine) as session:
                source = session.scalar(select(Source).where(Source.name == config["name"]))
                if not source.enabled:
                    continue
                source_id = source.id
                source.last_attempt_at = utc_now()
                sr = session.scalar(select(SourceRun).where(SourceRun.run_id == run_id, SourceRun.source_id == source_id))
                if sr is None:
                    sr = SourceRun(run_id=run_id, source_id=source_id, attempt_count=0)
                    session.add(sr)
                sr.status = "running"
                sr.started_at = utc_now()
                sr.completed_at = None
                sr.error_message = None
                sr.attempt_count += 1
                session.commit()
                sr_id = sr.id
            try:
                data = fetch_feed(client, config)
                parser = parse_pib if config["adapter_type"] == "pib" else parse_rss
                if parser is parse_rss:
                    candidates, stats = parser(data, config["domain"], cutoff_time,
                        verify_context=lambda url: fetch_context(client, url, config["domain"]))
                else:
                    candidates, stats = parser(data, config["domain"], cutoff_time)
                if stats["malformed"] and not stats["fetched"]:
                    raise ValueError("Feed could not be parsed")
                inserted = duplicates = 0
                with Session(db_engine) as session:
                    for item in candidates:
                        existing = session.scalar(select(Article).where(Article.canonical_url_hash == item.url_hash))
                        if existing:
                            existing.last_seen_at = utc_now()
                            if item.analysis_excerpt:
                                existing.analysis_excerpt = item.analysis_excerpt
                            if item.relevance_context:
                                existing.relevance_context = item.relevance_context
                            duplicates += 1
                            continue
                        category = session.scalar(select(Category).where(Category.slug == item.category))
                        if category is None:
                            category = Category(name=item.category.replace("-", " ").title(), slug=item.category)
                            session.add(category)
                            session.flush()
                        article = Article(source_id=source_id, title=item.title, summary=item.summary,
                                          original_url=item.url, canonical_url_hash=item.url_hash,
                                          published_at=item.published_at, analysis_excerpt=item.analysis_excerpt,
                                          relevance_context=item.relevance_context)
                        session.add(article)
                        session.flush()
                        session.add(ArticleCategory(article_id=article.id, category_id=category.id, is_primary=True))
                        inserted += 1
                    sr = session.get(SourceRun, sr_id)
                    sr.status = "completed"
                    sr.completed_at = utc_now()
                    sr.fetched_count = stats["fetched"]
                    sr.inserted_count = inserted
                    if stats["missing_time"]:
                        sr.error_message = f'{stats["missing_time"]} records lacked a precise publication time and were skipped.'
                    session.get(Source, source_id).last_success_at = utc_now()
                    session.commit()
                totals["fetched_count"] += stats["fetched"]
                totals["inserted_count"] += inserted
                totals["duplicate_count"] += duplicates
                report["sources"].append(dict(name=config["name"], status="completed",
                                               inserted=inserted, duplicates=duplicates, **stats))
            except Exception as exc:
                totals["failed_source_count"] += 1
                with Session(db_engine) as session:
                    sr = session.get(SourceRun, sr_id)
                    sr.status = "failed"
                    sr.completed_at = utc_now()
                    sr.error_message = str(exc)[:500]
                    session.commit()
                report["sources"].append(dict(name=config["name"], status="failed", error=str(exc)[:500]))
        with Session(db_engine) as session:
            run = session.get(CollectionRun, run_id)
            for key, value in totals.items():
                setattr(run, key, value)
            count = len(report["sources"])
            failed = totals["failed_source_count"]
            run.status = "failed" if count and failed == count else "partial" if failed else "completed"
            run.completed_at = utc_now()
            session.commit()
            report.update(run_id=run_id, status=run.status, **totals)
        from app.processing import process_articles
        report["processing"] = process_articles(db_engine)
        return report
    finally:
        if own_client:
            client.close()


if __name__ == "__main__":
    print(json.dumps(collect(), ensure_ascii=True, indent=2))

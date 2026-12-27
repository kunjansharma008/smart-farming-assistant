from sqlalchemy import Boolean, Column, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from .database import Base, UTCDateTime, utc_now


class Source(Base):
    __tablename__ = "sources"
    id = Column(Integer, primary_key=True)
    name = Column(String(150), nullable=False, unique=True)
    website_url = Column(Text, nullable=False)
    feed_url = Column(Text)
    adapter_type = Column(String(30), nullable=False)
    source_kind = Column(String(30), nullable=False)
    enabled = Column(Boolean, nullable=False, default=True)
    last_success_at = Column(UTCDateTime())
    last_attempt_at = Column(UTCDateTime())
    created_at = Column(UTCDateTime(), nullable=False, default=utc_now)
    updated_at = Column(UTCDateTime(), nullable=False, default=utc_now, onupdate=utc_now)


class Story(Base):
    __tablename__ = "stories"
    id = Column(Integer, primary_key=True)
    story_key = Column(String(64), nullable=False, unique=True)
    title = Column(Text, nullable=False)
    created_at = Column(UTCDateTime(), nullable=False, default=utc_now)


class Article(Base):
    __tablename__ = "articles"
    id = Column(Integer, primary_key=True)
    source_id = Column(Integer, ForeignKey("sources.id"), nullable=False, index=True)
    title = Column(Text, nullable=False)
    summary = Column(Text)
    original_url = Column(Text, nullable=False)
    canonical_url_hash = Column(String(64), nullable=False, unique=True)
    published_at = Column(UTCDateTime(), index=True)
    first_seen_at = Column(UTCDateTime(), nullable=False, default=utc_now, index=True)
    last_seen_at = Column(UTCDateTime(), nullable=False, default=utc_now)
    language = Column(String(10), nullable=False, default="en")
    country_code = Column(String(2), nullable=False, default="IN")
    state_name = Column(String(100), index=True)
    content_hash = Column(String(64))
    is_active = Column(Boolean, nullable=False, default=True)
    analysis_excerpt = Column(Text)
    relevance_context = Column(Text)
    relevance_score = Column(Integer, index=True)
    relevance_reason = Column(Text)
    ai_summary = Column(Text)
    summary_method = Column(String(40))
    summary_basis = Column(String(40))
    story_id = Column(Integer, ForeignKey("stories.id", name="fk_articles_story_id"), index=True)
    story_match_score = Column(Integer)
    processed_at = Column(UTCDateTime())
    processing_version = Column(String(20))


class Category(Base):
    __tablename__ = "categories"
    id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False)
    slug = Column(String(100), nullable=False, unique=True)
    description = Column(Text)


class ArticleCategory(Base):
    __tablename__ = "article_categories"
    article_id = Column(Integer, ForeignKey("articles.id"), primary_key=True)
    category_id = Column(Integer, ForeignKey("categories.id"), primary_key=True)
    is_primary = Column(Boolean, nullable=False, default=False)


class CollectionRun(Base):
    __tablename__ = "collection_runs"
    id = Column(Integer, primary_key=True)
    trigger_type = Column(String(20), nullable=False)
    scheduled_for = Column(UTCDateTime())
    started_at = Column(UTCDateTime())
    completed_at = Column(UTCDateTime())
    status = Column(String(20), nullable=False, default="pending")
    fetched_count = Column(Integer, nullable=False, default=0)
    inserted_count = Column(Integer, nullable=False, default=0)
    duplicate_count = Column(Integer, nullable=False, default=0)
    failed_source_count = Column(Integer, nullable=False, default=0)
    __table_args__ = (UniqueConstraint("trigger_type", "scheduled_for"),)


class SourceRun(Base):
    __tablename__ = "source_runs"
    id = Column(Integer, primary_key=True)
    run_id = Column(Integer, ForeignKey("collection_runs.id"), nullable=False, index=True)
    source_id = Column(Integer, ForeignKey("sources.id"), nullable=False, index=True)
    started_at = Column(UTCDateTime())
    completed_at = Column(UTCDateTime())
    status = Column(String(20), nullable=False, default="pending")
    fetched_count = Column(Integer, nullable=False, default=0)
    inserted_count = Column(Integer, nullable=False, default=0)
    error_message = Column(Text)
    attempt_count = Column(Integer, nullable=False, default=0)
    __table_args__ = (UniqueConstraint("run_id", "source_id"),)


class SchedulerState(Base):
    __tablename__ = "scheduler_state"
    id = Column(Integer, primary_key=True)
    job_name = Column(String(100), nullable=False, unique=True)
    interval_seconds = Column(Integer, nullable=False, default=7200)
    next_run_at = Column(UTCDateTime(), nullable=False)
    lease_expires_at = Column(UTCDateTime())
    worker_id = Column(String(100))
    updated_at = Column(UTCDateTime(), nullable=False, default=utc_now, onupdate=utc_now)


class AppNotification(Base):
    __tablename__ = "app_notifications"
    id = Column(Integer, primary_key=True)
    scheduled_for = Column(UTCDateTime(), nullable=False, unique=True)
    run_id = Column(Integer, ForeignKey("collection_runs.id"))
    title = Column(String(200), nullable=False)
    payload_json = Column(Text, nullable=False)
    article_count = Column(Integer, nullable=False, default=0)
    created_at = Column(UTCDateTime(), nullable=False, default=utc_now)
    read_at = Column(UTCDateTime())

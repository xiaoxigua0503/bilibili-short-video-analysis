from datetime import datetime, timezone
from sqlalchemy import (
    BigInteger,
    String,
    Text,
    Integer,
    Float,
    DateTime,
    ForeignKey,
    CheckConstraint,
    Index,
    Boolean,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow():
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Account(Base):
    __tablename__ = "accounts"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    avatar: Mapped[str | None] = mapped_column(Text)
    profile_url: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    following: Mapped[int | None] = mapped_column(BigInteger)
    total_views: Mapped[int | None] = mapped_column(BigInteger)
    total_likes: Mapped[int | None] = mapped_column(BigInteger)
    enriched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    metadata_extra: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    qualification: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    verification: Mapped[str | None] = mapped_column(Text)
    level: Mapped[int | None] = mapped_column(Integer)
    tags: Mapped[list | None] = mapped_column(JSONB(none_as_null=True))
    followers: Mapped[int | None] = mapped_column(BigInteger)
    video_count: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    source: Mapped[str] = mapped_column(Text)
    __table_args__ = (CheckConstraint("id > 0"),)


class Video(Base):
    __tablename__ = "videos"
    id: Mapped[str] = mapped_column(String(20), primary_key=True)
    aid: Mapped[int | None] = mapped_column(BigInteger, unique=True)
    cid: Mapped[int | None] = mapped_column(BigInteger)
    creator_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("accounts.id"), index=True)
    description: Mapped[str | None] = mapped_column(Text)
    thumbnail: Mapped[str | None] = mapped_column(Text)
    metadata_extra: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    title: Mapped[str] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    duration: Mapped[int] = mapped_column(Integer)
    views: Mapped[int | None] = mapped_column(BigInteger)
    likes: Mapped[int | None] = mapped_column(BigInteger)
    favorites: Mapped[int | None] = mapped_column(BigInteger)
    shares: Mapped[int | None] = mapped_column(BigInteger)
    comments: Mapped[int | None] = mapped_column(BigInteger)
    danmaku: Mapped[int | None] = mapped_column(BigInteger)
    coins: Mapped[int | None] = mapped_column(BigInteger)
    tags: Mapped[list | None] = mapped_column(JSONB(none_as_null=True))
    category: Mapped[str | None] = mapped_column(String(100), index=True)
    game: Mapped[str | None] = mapped_column(String(100), index=True)
    gaming_evidence: Mapped[str] = mapped_column(Text)
    url: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text)
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    enriched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (CheckConstraint("duration > 0 AND duration < 600"),)


class Comment(Base):
    __tablename__ = "comments"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    video_id: Mapped[str] = mapped_column(ForeignKey("videos.id"), index=True)
    parent_id: Mapped[str | None] = mapped_column(String(40), index=True)
    root_id: Mapped[str | None] = mapped_column(String(40))
    reply_count: Mapped[int | None] = mapped_column(BigInteger)
    source: Mapped[str | None] = mapped_column(Text)
    metadata_extra: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    content: Mapped[str] = mapped_column(Text)
    likes: Mapped[int | None] = mapped_column(BigInteger)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Danmaku(Base):
    __tablename__ = "danmaku"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    video_id: Mapped[str] = mapped_column(ForeignKey("videos.id"), index=True)
    metadata_extra: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    content: Mapped[str] = mapped_column(Text)
    source: Mapped[str | None] = mapped_column(Text)
    offset_seconds: Mapped[float] = mapped_column(Float)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    status: Mapped[str] = mapped_column(String(30), default="queued", index=True)
    config: Mapped[dict] = mapped_column(JSONB)
    checkpoint: Mapped[dict] = mapped_column(JSONB, default=dict)
    stats: Mapped[dict] = mapped_column(JSONB, default=dict)
    stop_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)


class JobLog(Base):
    __tablename__ = "job_logs"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"), index=True)
    level: Mapped[str] = mapped_column(String(10))
    message: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


Index("ix_videos_game_published", Video.game, Video.published_at)


class Candidate(Base):
    """Discovery inventory; never included in the analytical account population."""

    __tablename__ = "channel_candidates"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    keyword: Mapped[str] = mapped_column(String(100), index=True)
    status: Mapped[str] = mapped_column(String(30), default="discovered", index=True)
    profile: Mapped[dict] = mapped_column(JSONB, default=dict)
    evidence: Mapped[dict] = mapped_column(JSONB, default=dict)
    source: Mapped[str] = mapped_column(Text)
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Archive(Base):
    """Public creator inventory, including ineligible long/non-gaming videos."""

    __tablename__ = "channel_archives"
    id: Mapped[str] = mapped_column(String(20), primary_key=True)
    creator_id: Mapped[int] = mapped_column(ForeignKey("channel_candidates.id"), index=True)
    payload: Mapped[dict] = mapped_column(JSONB)
    source: Mapped[str] = mapped_column(Text)
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class StageState(Base):
    __tablename__ = "collection_stages"
    id: Mapped[str] = mapped_column(String(160), primary_key=True)
    stage: Mapped[str] = mapped_column(String(40), index=True)
    scope: Mapped[str] = mapped_column(String(100), index=True)
    status: Mapped[str] = mapped_column(String(30), default="pending", index=True)
    checkpoint: Mapped[dict] = mapped_column(JSONB, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str | None] = mapped_column(Text)
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


Index("ix_comments_video_root", Comment.video_id, Comment.root_id)

# Keyset-compatible ordering and per-video text lookups. Existing deployments build
# these concurrently using backend.utils.index_assets before the next API startup.
Index('ix_comments_collected_id', Comment.collected_at.desc(), Comment.id)
Index('ix_comments_published_id', Comment.published_at.desc().nullslast(), Comment.id)
Index('ix_comments_likes_id', Comment.likes.desc().nullslast(), Comment.id)
Index('ix_danmaku_collected_id', Danmaku.collected_at.desc(), Danmaku.id)
Index('ix_danmaku_published_id', Danmaku.published_at.desc().nullslast(), Danmaku.id)
Index('ix_danmaku_video_offset', Danmaku.video_id, Danmaku.offset_seconds)
Index('ix_danmaku_offset_id', Danmaku.offset_seconds.desc().nullslast(), Danmaku.id)

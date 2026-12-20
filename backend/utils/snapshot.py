"""Export a timestamped validity audit and public CSVs from the live database."""

import csv
import json
from sqlalchemy import select, func
from backend.config import ROOT, COMMENT_LIMIT
from backend.database.models import Account, Video, Comment, Danmaku, Job, utcnow
from backend.database.session import SessionLocal
from backend.api.routes import csv_safe
from backend.analytics.service import load_frames, METRICS
from backend.analytics.game_context import SCOPE_LABELS
from backend.analytics.progress import collection_progress
from backend.crawler.normalize import GAME_TIDS
from backend.crawler.client import saved_session_status
import pandas as pd


def audit(db):
    accounts, videos = load_frames(db)
    partition_ids = pd.to_numeric(
        videos.gaming_evidence.astype("string").str.extract(r"tid=(\d+)", expand=False),
        errors="coerce",
    )
    valid_partitions = partition_ids.isin(GAME_TIDS)
    valid_ids = videos.id.astype("string").str.fullmatch(r"BV[0-9A-Za-z]{10}").fillna(False)
    valid_durations = videos.duration.gt(0) & videos.duration.lt(600)
    valid_videos = valid_partitions & valid_ids & valid_durations
    valid_accounts = (
        accounts.id.isin(videos.loc[valid_videos, "creator_id"])
        & pd.to_numeric(accounts.id, errors="coerce").gt(0)
        & accounts.name.astype("string").str.strip().ne("").fillna(False)
    )
    count_accounts = db.scalar(select(func.count(Account.id)))
    count_videos = db.scalar(select(func.count(Video.id)))
    report = {
        "generated_at": utcnow().isoformat(),
        "authentication": saved_session_status(),
        "counts": {
            "accounts": count_accounts,
            "videos": count_videos,
            "comments": db.scalar(select(func.count(Comment.id))),
            "danmaku": db.scalar(select(func.count(Danmaku.id))),
        },
        "valid_unique_accounts": int(valid_accounts.sum()),
        "valid_unique_videos": int(valid_videos.sum()),
        "account_duplicates": int(accounts.id.duplicated().sum()),
        "video_duplicates": int(videos.id.duplicated().sum()),
        "orphan_accounts": int(count_accounts - len(accounts)),
        "invalid_duration": int((~valid_durations).sum()),
        "invalid_gaming_partition": int((~valid_partitions).sum()),
        "invalid_video_id": int((~valid_ids).sum()),
        "duration_range_seconds": [int(videos.duration.min()), int(videos.duration.max())]
        if len(videos)
        else None,
        "distinct_games": int(videos.loc[~videos.game.isin(SCOPE_LABELS), "game"].nunique()),
        "game_classification_statuses": videos.game_status.value_counts().to_dict(),
        "game_classification_confidence": videos.game_confidence.value_counts().to_dict(),
        "non_single_game_videos": int(videos.game.isin(SCOPE_LABELS).sum()),
        "enriched_videos": int(videos.enriched_at.notna().sum()),
        "complete_engagement_samples": int(videos.engagement_rate.notna().sum()),
        "account_missing": {
            k: int(accounts[k].isna().sum())
            for k in ["verification", "level", "tags", "followers", "video_count", "created_at"]
        },
        "video_missing": {
            k: int(videos[k].isna().sum())
            for k in [*METRICS, "published_at", "tags", "enriched_at"]
        },
        "partition_coverage": {
            str(k): int(n) for k, n in videos.groupby("category", dropna=False).size().items()
        },
        "jobs": [
            {
                "id": j.id,
                "status": j.status,
                "checkpoint": j.checkpoint,
                "stats": j.stats,
                "error": j.error,
            }
            for j in db.scalars(select(Job))
        ],
    }
    report["channel_first"] = collection_progress(db)
    report["sampling"] = {
        "channels": 500, "videos_per_channel": 10, "videos": 5000,
        "order": "click", "comment_limit_including_replies": COMMENT_LIMIT,
        "comment_sort": "platform_default_popular", "danmaku_sampling_limit": None,
    }
    # Analytics frames omit metadata_extra to avoid loading large raw payloads.
    # Read only the owner evidence needed by this independent validity check.
    owners = db.execute(
        select(Video.creator_id, Video.enriched_at, Video.metadata_extra["owner"]["mid"])
    ).all()
    report["detail_owner_mismatches"] = sum(
        owner is not None and owner != creator for creator, _, owner in owners
    )
    report["detail_owner_evidence_missing"] = sum(
        enriched is not None and owner is None for _, enriched, owner in owners
    )
    report["comment_limit_violations"] = report["channel_first"]["comment_limit_violations"]
    report["targets_met"] = report["channel_first"]["targets_met"]
    return report


def main():
    with SessionLocal() as db:
        # The audit and both CSVs share one consistent PostgreSQL snapshot.
        db.connection(execution_options={"isolation_level": "REPEATABLE READ"})
        report = audit(db)
        (ROOT / "data/processed/collection-audit.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        for model in (Account, Video):
            with (ROOT / f"data/exports/{model.__tablename__}.csv").open(
                "w", encoding="utf-8-sig", newline=""
            ) as f:
                writer = csv.writer(f)
                writer.writerow([c.name for c in model.__table__.columns])
                for row in db.scalars(
                    select(model).order_by(model.id).execution_options(yield_per=500)
                ):
                    writer.writerow(
                        [csv_safe(getattr(row, c.name)) for c in model.__table__.columns]
                    )
        print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

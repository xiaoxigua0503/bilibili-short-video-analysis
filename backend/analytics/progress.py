"""Truthful balanced-sample and field-completeness audit, calculated with Pandas/NumPy."""

import re
import json
import pandas as pd
from sqlalchemy import select, func
from backend.database.models import (
    Account,
    Video,
    Candidate,
    Comment,
    Danmaku,
    StageState,
    Job,
)
from backend.crawler.normalize import GAME_TIDS
from backend.config import (
    VIDEOS_PER_CHANNEL,
    TARGET_CHANNELS,
    TARGET_VIDEOS,
    COMMENT_LIMIT,
)

ACCOUNT_FIELDS = [
    "name",
    "avatar",
    "profile_url",
    "description",
    "verification",
    "level",
    "created_at",
    "tags",
    "followers",
    "following",
    "video_count",
    "total_views",
    "total_likes",
]
VIDEO_FIELDS = [
    "aid",
    "cid",
    "creator_id",
    "title",
    "description",
    "thumbnail",
    "published_at",
    "duration",
    "category",
    "game",
    "tags",
    "views",
    "likes",
    "coins",
    "favorites",
    "shares",
    "comments",
    "danmaku",
    "url",
]


def frame(db, model, fields=None):
    fields = fields or [c.name for c in model.__table__.columns]
    return pd.DataFrame(
        db.execute(
            select(
                *(
                    func.jsonb_build_object(
                        "ranking", model.metadata_extra["ranking"]
                    ).label("metadata_extra")
                    if model is Video and key == "metadata_extra"
                    else getattr(model, key)
                    for key in fields
                )
            )
        ).all(),
        columns=fields,
    )


def completeness(df, fields, dataset):
    return [
        dict(
            dataset=dataset,
            field=field,
            available=int(df[field].notna().sum()),
            missing=int(df[field].isna().sum()),
            total=len(df),
            percent=round(float(df[field].notna().mean()) * 100, 2)
            if len(df)
            else None,
        )
        for field in fields
    ]


def text_field_completeness(db, model, total):
    """Aggregate operational counters in SQL; calculate field rates with Pandas."""
    columns = list(model.__table__.columns)
    observed = db.execute(
        select(*(func.count(getattr(model, col.name)) for col in columns))
    ).one()
    values = pd.DataFrame(
        {"field": [col.name for col in columns], "available": list(observed)}
    )
    values["total"] = total
    values["missing"] = total - values.available
    values["percent"] = (
        values.available.div(total if total else float("nan")).mul(100).round(2)
    )
    return json.loads(values.to_json(orient="records", force_ascii=False))


def collection_progress(db):
    a = frame(db, Account, ["id", "enriched_at", "qualification", *ACCOUNT_FIELDS])
    v = frame(
        db,
        Video,
        ["id", "enriched_at", "gaming_evidence", "metadata_extra", *VIDEO_FIELDS],
    )
    c = frame(db, Candidate, ["id", "status", "profile", "source"])
    s = frame(db, StageState, ["stage", "scope", "status", "error"])
    from backend.crawler.channels import profile_record

    candidate_profiles = pd.DataFrame(
        [
            profile_record(row.id, row.profile or {}, row.source)
            for row in c.itertuples()
        ],
        columns=["id", *ACCOUNT_FIELDS],
    )
    # IDs, ownership and positive gaming evidence are checked independently of mere row counts.
    valid = v.duration.between(1, 599) & v.id.str.fullmatch(
        r"BV[0-9A-Za-z]{10}"
    ).fillna(False)
    gaming = v.gaming_evidence.map(
        lambda value: bool(
            (m := re.search(r"tid=(\d+)", value or "")) and int(m[1]) in GAME_TIDS
        )
    )
    valid = valid & gaming & v.creator_id.isin(a.id) & v.published_at.notna()
    group = v.loc[valid].groupby("creator_id").size()
    size10 = group[group.eq(VIDEOS_PER_CHANNEL)].index
    qualified_ids = c.loc[c.status.isin(["qualified", "selected"]), "id"]
    evidence_ids = a.loc[
        a.qualification.map(
            lambda e: (
                isinstance(e, dict)
                and (e.get("eligible") or 0) >= VIDEOS_PER_CHANNEL
                and (e.get("gaming_ratio") or 0) >= 0.7
            )
        ),
        "id",
    ]
    balanced = size10.intersection(qualified_ids).intersection(evidence_ids)
    ranked_channels = 0
    for mid, rows in v.loc[valid, ["creator_id", "metadata_extra"]].groupby(
        "creator_id"
    ):
        ranked = [((extra or {}).get("ranking") or {}) for extra in rows.metadata_extra]
        if (
            len(ranked) == VIDEOS_PER_CHANNEL
            and all(
                r.get("order") == "click"
                and r.get("owner_mid") == mid
                and isinstance(r.get("views"), int)
                for r in ranked
            )
            and {r.get("eligible_rank") for r in ranked}
            == set(range(1, VIDEOS_PER_CHANNEL + 1))
        ):
            values = [
                r["views"] for r in sorted(ranked, key=lambda r: r["eligible_rank"])
            ]
            ranked_channels += values == sorted(values, reverse=True)
    core = [
        "aid",
        "cid",
        "published_at",
        "duration",
        "category",
        "views",
        "likes",
        "coins",
        "favorites",
        "shares",
        "comments",
        "danmaku",
    ]
    enriched = v.enriched_at.notna() & v[core].notna().all(axis=1) & valid
    enriched_groups = v.loc[enriched].groupby("creator_id").size()
    # Operational volume counters must not load potentially millions of text bodies.
    comment_count, replies = db.execute(
        select(func.count(Comment.id), func.count(Comment.parent_id))
    ).one()
    dm_count = db.scalar(select(func.count(Danmaku.id)))
    per_video_comments = pd.Series(
        [
            n
            for _, n in db.execute(
                select(Comment.video_id, func.count()).group_by(Comment.video_id)
            )
        ],
        dtype="int64",
    )
    jobs = frame(db, Job, ["status"])
    stages = []
    for name in (
        "discovery",
        "qualification",
        "account_enrichment",
        "video_list",
        "video_enrichment",
        "comments",
        "danmaku",
        "validation",
    ):
        subset = s.loc[s.stage.eq(name)]
        if name in ("video_enrichment", "comments", "danmaku"):
            subset = subset.loc[subset.scope.isin(v.id)]
        stages.append(
            dict(
                stage=name,
                total=len(subset),
                completed=int(subset.status.eq("completed").sum()),
                skipped=int(subset.status.eq("skipped").sum()),
                blocked=int(subset.status.eq("blocked").sum()),
                pending=int((~subset.status.isin(["completed", "rejected", "skipped"])).sum()),
                planned=TARGET_VIDEOS
                if name in ("video_enrichment", "comments", "danmaku")
                else (TARGET_CHANNELS if name == "validation" else None),
                unstarted=max(0, TARGET_VIDEOS - len(subset))
                if name in ("video_enrichment", "comments", "danmaku")
                else None,
            )
        )
    details_collected = int((v.enriched_at.notna() & valid).sum())
    complete = (
        len(a) == TARGET_CHANNELS
        and len(v) == TARGET_VIDEOS
        and int(valid.sum()) == TARGET_VIDEOS
        and len(balanced) == TARGET_CHANNELS
        and ranked_channels == TARGET_CHANNELS
        and details_collected == TARGET_VIDEOS
        and int(a.enriched_at.notna().sum()) == TARGET_CHANNELS
    )
    return dict(
        accounts=len(a),
        videos=len(v),
        candidates=len(c),
        qualified_channels=len(qualified_ids),
        enriched_accounts=int(a.enriched_at.notna().sum()),
        channels_with_10=len(balanced),
        enriched_channels_with_10=int(
            enriched_groups.reindex(balanced, fill_value=0).eq(VIDEOS_PER_CHANNEL).sum()
        ),
        ranked_channels=ranked_channels,
        valid_videos=int(valid.sum()),
        enriched_videos=int(enriched.sum()),
        video_details_collected=details_collected,
        comments=comment_count,
        replies=replies,
        top_level_comments=comment_count - replies,
        danmaku=dm_count,
        target_accounts=TARGET_CHANNELS,
        target_videos=TARGET_VIDEOS,
        videos_per_channel=VIDEOS_PER_CHANNEL,
        comment_limit=COMMENT_LIMIT,
        comment_limit_violations=int(per_video_comments.gt(COMMENT_LIMIT).sum()),
        comment_samples_at_limit=int(per_video_comments.eq(COMMENT_LIMIT).sum()),
        targets_met=complete,
        remaining_channels=max(0, 500 - len(balanced)),
        remaining_videos=max(0, 5000 - details_collected),
        errors=int(jobs.status.isin(["blocked", "failed"]).sum()),
        text_coverage={
            name: int(((s.stage == name) & s.status.eq("completed")).sum())
            for name in ("comments", "danmaku")
        },
        candidate_metadata=completeness(
            candidate_profiles, ACCOUNT_FIELDS, "candidates"
        ),
        candidate_status={str(k): int(n) for k, n in c.status.value_counts().items()},
        text_metadata={
            "comments": text_field_completeness(db, Comment, comment_count),
            "danmaku": text_field_completeness(db, Danmaku, dm_count),
        },
        metadata=completeness(a, ACCOUNT_FIELDS, "accounts")
        + completeness(v, VIDEO_FIELDS, "videos"),
        stages=stages,
        blockers=s.loc[s.status.eq("blocked"), ["stage", "scope", "error"]]
        .where(pd.notna(s), None)
        .to_dict("records"),
    )

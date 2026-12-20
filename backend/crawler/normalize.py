"""Strict adapters for public Bilibili page/API data. Missing is never zero."""

from datetime import datetime, timezone

# Legacy 201 is 科学科普, not a game partition. New IDs follow the public game channel taxonomy.
GAME_TIDS = {4, 17, 19, 65, 121, 136, 171, 172, 173, 1008, *range(2064, 2080)}


def integer(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, float) and not value.is_integer():
        return None
    try:
        n = int(value)
        return n if n >= 0 else None
    except (ValueError, TypeError, OverflowError):
        return None


def timestamp(value):
    n = integer(value)
    if not n:
        return None
    try:
        return datetime.fromtimestamp(n, tz=timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None


def duration(value):
    if isinstance(value, str) and ":" in value:
        parts = value.split(":")
        if not all(x.isdigit() for x in parts) or len(parts) not in (2, 3):
            return None
        if any(int(x) >= 60 for x in parts[1:]):
            return None
        return sum(int(x) * 60**i for i, x in enumerate(reversed(parts)))
    return integer(value)


def normalize_detail(state, existing):
    row = (state or {}).get("videoData") or {}
    if row.get("bvid") != existing.id:
        raise ValidationFailure("视频标识不一致")
    seconds = duration(row.get("duration"))
    if not seconds or seconds >= 600:
        raise ValidationFailure("视频不符合短视频定义")
    stat = row.get("stat") or {}
    owner = row.get("owner") or {}
    if integer(owner.get("mid")) != existing.creator_id:
        raise ValidationFailure("创作者标识不一致")
    tags = [
        t["tag_name"]
        for t in (state.get("tags") or [])
        if isinstance(t, dict) and t.get("tag_name")
    ]
    up = state.get("upData") or {}
    account = dict(
        id=existing.creator_id,
        name=owner.get("name") or up.get("name"),
        source=existing.url,
        avatar=owner.get("face") or up.get("face"),
        profile_url=f"https://space.bilibili.com/{existing.creator_id}",
        description=up.get("sign", up.get("description")),
        following=integer(up.get("attention", up.get("friend"))),
        followers=integer(up.get("fans", up.get("follower"))),
        level=integer(
            (up.get("level_info") or {}).get("current_level", up.get("level"))
        ),
        verification=(up.get("Official") or up.get("official") or {}).get("title"),
        video_count=integer(up.get("archiveCount")),
        created_at=timestamp(up.get("regtime")),
    )
    from backend.analytics.games import classify_game

    classification = classify_game(row.get("title") or existing.title, tags)
    video = dict(
        game=classification["game"],
        id=existing.id,
        aid=integer(row.get("aid")),
        cid=integer(row.get("cid")),
        creator_id=existing.creator_id,
        title=row.get("title") or existing.title,
        published_at=timestamp(row.get("pubdate")),
        duration=seconds,
        source=existing.url,
        gaming_evidence=existing.gaming_evidence,
        url=existing.url,
        tags=tags or None,
        description=row.get("desc"),
        thumbnail=row.get("pic"),
        category=row.get("tname_v2")
        or row.get("tname")
        or getattr(existing, "category", None),
        metadata_extra={
            "game_classification": classification,
            **{
                k: row[k]
                for k in (
                    "tid",
                    "owner",
                    "stat",
                    "redirect_url",
                    "tid_v2",
                    "ctime",
                    "dimension",
                    "dynamic",
                    "copyright",
                    "videos",
                    "state",
                    "rights",
                    "pages",
                    "honor_reply",
                    "desc_v2",
                    "argue_info",
                    "is_chargeable_season",
                    "is_story",
                    "is_upower_exclusive",
                    "is_upower_preview",
                    "enable_vt",
                    "vt_display",
                )
                if k in row
            },
        },
        enriched_at=datetime.now(timezone.utc),
        **{
            field: integer(stat.get(key))
            for field, key in {
                "views": "view",
                "likes": "like",
                "favorites": "favorite",
                "shares": "share",
                "comments": "reply",
                "danmaku": "danmaku",
                "coins": "coin",
            }.items()
        },
    )
    return account, video


class ValidationFailure(ValueError):
    """Safe public metadata validation message, never arbitrary transport exception text."""

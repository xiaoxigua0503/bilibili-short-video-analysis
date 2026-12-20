"""Text asset integration uses the disposable schema, never research data."""

import csv
import io
from datetime import UTC, datetime

import pytest

from backend.database.models import Comment, Danmaku


@pytest.fixture
def texts(sample):
    db = sample
    now = datetime(2025, 1, 2, 16, 0, tzinfo=UTC)
    db.add_all(
        [
            Comment(
                id="100000000000000001",
                video_id="BVTEST000001",
                content="=TEST_ONLY_游戏根评论",
                likes=20,
                reply_count=2,
                published_at=now,
                source="test",
            ),
            Comment(
                id="100000000000000002",
                video_id="BVTEST000001",
                parent_id="100000000000000001",
                root_id="100000000000000001",
                content="TEST_ONLY_游戏回复",
                likes=None,
                reply_count=None,
                published_at=now,
                source="test",
            ),
            Comment(
                id="100000000000000003",
                video_id="BVTEST000002",
                content="TEST_ONLY_其他内容",
                likes=0,
                source="test",
            ),
            Danmaku(
                id="200000000000000001",
                video_id="BVTEST000001",
                content="TEST_ONLY_游戏弹幕",
                offset_seconds=11.5,
                published_at=now,
                metadata_extra={
                    "cid": "9007199254740993",
                    "mode": 1,
                    "color": 16777215,
                },
                source="test",
            ),
            Danmaku(
                id="200000000000000002",
                video_id="BVTEST000001",
                content="TEST_ONLY_弹幕二",
                offset_seconds=18,
                source="test",
            ),
            Danmaku(
                id="200000000000000003",
                video_id="BVTEST000002",
                content="TEST_ONLY_其他弹幕",
                offset_seconds=35,
                source="test",
            ),
        ]
    )
    db.commit()
    return db


def test_comment_pagination_filters_stats_thread_and_export(client, texts):
    data = client.get("/api/assets/comments?page_size=1&sort=likes").json()
    assert data["total"] == 3 and len(data["items"]) == 1
    assert data["items"][0]["id"] == "100000000000000001"
    assert data["items"][0]["creator_id"] == "900001"
    assert client.get("/api/assets/comments?comment_type=reply").json()["total"] == 1
    assert (
        client.get("/api/assets/comments?min_likes=0").json()["total"] == 2
    )  # NULL is not zero
    assert client.get("/api/assets/comments?q=%25").json()["total"] == 0
    assert (
        client.get("/api/assets/comments?start=2025-01-03&end=2025-01-03").json()[
            "total"
        ]
        == 2
    )
    assert client.get("/api/assets/comments?creator_id=900002").json()["total"] == 0
    assert (
        client.get(
            "/api/assets/comments?game=TEST_GAME&category=单机游戏&video_id=BVTEST000001"
        ).json()["total"]
        == 2
    )
    stats = client.get("/api/assets/comments/stats").json()
    assert (
        stats["total"],
        stats["top_level"],
        stats["replies"],
        stats["covered_videos"],
    ) == (3, 2, 1, 2)
    assert stats["platform_reported"] == 20 and stats["comment_limit"] == 50
    detail = client.get("/api/assets/comments/100000000000000002").json()
    assert len(detail["thread"]) == 2 and detail["root_id"] == "100000000000000001"
    response = client.get("/api/assets/comments/export?min_likes=1")
    rows = list(csv.DictReader(io.StringIO(response.text.lstrip("\ufeff"))))
    assert len(rows) == 1 and rows[0]["content"].startswith("'=")
    assert rows[0]["likes"] == "20"


def test_danmaku_filters_timeline_relationships(client, texts):
    data = client.get(
        "/api/assets/danmaku?min_offset=11&max_offset=20&sort=offset_seconds&direction=asc"
    ).json()
    assert data["total"] == 2 and data["items"][0]["offset_seconds"] == 11.5
    assert data["items"][0]["cid"] == "9007199254740993"
    assert data["items"][0]["mode"] == 1
    stats = client.get("/api/assets/danmaku/stats").json()
    assert (
        stats["average_per_covered_video"] == 1.5 and stats["platform_reported"] == 30
    )
    timeline = client.get("/api/assets/danmaku/timeline?video_id=BVTEST000001").json()
    assert timeline["total"] == 2 and timeline["chart"]["option"]["series"][0][
        "data"
    ] == [["10", 2]]
    assert (
        len(
            list(
                csv.DictReader(
                    io.StringIO(
                        client.get(
                            "/api/assets/danmaku/export?min_offset=30"
                        ).text.lstrip("\ufeff")
                    )
                )
            )
        )
        == 1
    )
    video = client.get("/api/assets/records/videos/BVTEST000001").json()
    assert (
        video["collected_comments"] == 2
        and video["collected_danmaku"] == 2
        and video["account"]["id"] == "900001"
    )
    account = client.get("/api/assets/records/accounts/900001").json()
    assert account["collected_comments"] == 3 and account["collected_videos"] == 4
    assert client.get("/api/assets/records/accounts/nope").status_code == 422
    assert client.get("/api/assets/comments/not-found").status_code == 404
    assert client.get("/api/assets/danmaku?sort=likes").status_code == 422


@pytest.mark.parametrize(
    "query",
    [
        "min_offset=10&max_offset=1",
        "min_likes=10&max_likes=1",
        "start=2025-02-01&end=2025-01-01",
        "page_size=101",
        "page=0",
    ],
)
def test_invalid_text_filter_ranges(client, query):
    assert client.get("/api/assets/comments?" + query).status_code == 422


def test_missing_text_is_not_zero_platform_engagement(client, sample):
    result = client.get("/api/assets/danmaku/stats").json()
    assert (
        result["total"] == 0
        and result["average_per_covered_video"] is None
        and result["platform_reported"] == 30
    )


def test_partition_id_filters_use_existing_gaming_evidence(client, texts):
    from sqlalchemy import update

    from backend.database.models import Video

    texts.execute(
        update(Video)
        .where(Video.id == "BVTEST000001")
        .values(gaming_evidence="public: tid=171; eligible", category=None)
    )
    texts.commit()
    assert client.get("/api/videos?category=tid:171").json()["total"] == 1
    assert client.get("/api/assets/comments?category=tid:171").json()["total"] == 2
    assert client.get("/api/assets/danmaku?category=tid:171").json()["total"] == 2
    assert (
        client.get("/api/assets/danmaku/stats?category=tid:171").json()["scope_videos"]
        == 1
    )
    assert "171" in client.get("/api/options").json()["category_ids"]

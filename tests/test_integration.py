import json
import pytest
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from backend.database.models import Account, Video, Comment, Danmaku, JobLog, Job
from backend.database.repository import upsert
from backend.analytics.service import analyze, load_frames
from backend.schemas import JobConfig


def test_postgres_upsert_keeps_known_fields(db):
    upsert(db, Account, [dict(id=1, name="TEST_ONLY", followers=42, source="test")])
    db.commit()
    upsert(db, Account, [dict(id=1, name="TEST_UPDATED", followers=None, source="test")])
    db.commit()
    row = db.get(Account, 1)
    db.refresh(row)
    assert row.followers == 42 and row.name == "TEST_UPDATED"
    assert db.scalar(select(func.count(Account.id))) == 1


@pytest.mark.parametrize("seconds", [0, 600, 900])
def test_postgres_rejects_invalid_duration(db, seconds):
    db.add(Account(id=1, name="TEST_ONLY", source="test"))
    db.flush()
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.add(
                Video(
                    id="BVTEST000001",
                    creator_id=1,
                    title="test",
                    duration=seconds,
                    url="test",
                    source="test",
                    gaming_evidence="test",
                )
            )
            db.flush()


def test_server_pagination_filters_and_ids(client, sample):
    r = client.get("/api/videos?page_size=2&page=2&sort=views&direction=asc")
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 4 and len(body["items"]) == 2
    assert body["items"][0]["views"] == 300 and isinstance(body["items"][0]["creator_id"], str)
    assert client.get("/api/videos?min_duration=200").json()["total"] == 1
    assert client.get("/api/videos?game=missing").json()["total"] == 0
    assert client.get("/api/videos?q=%25").json()["total"] == 0  # literal percent, not wildcard
    assert client.get("/api/videos?start=2025-01-02&end=2025-01-02").json()["total"] == 1
    assert client.get("/api/accounts?min_followers=10001").json()["total"] == 0
    assert client.get("/api/accounts").json()["items"][0]["collected_videos"] == 4


@pytest.mark.parametrize(
    "query",
    [
        "page=0",
        "page_size=101",
        "sort=__dict__",
        "min_duration=599&max_duration=1",
        "start=2025-02-01&end=2025-01-01",
    ],
)
def test_query_validation(client, query):
    assert client.get("/api/videos?" + query).status_code == 422


def test_empty_analysis_all_modules(db):
    for module in [
        "overview",
        "descriptive",
        "correlation",
        "comparison",
        "trends",
        "engagement",
        "text",
        "quality",
    ]:
        data = analyze(db, module)
        assert data["sample"] == {"accounts": 0, "videos": 0}
        assert data["charts"] == []
        assert "NaN" not in json.dumps(data, allow_nan=False)


@pytest.mark.parametrize(
    "module",
    ["overview", "descriptive", "correlation", "comparison", "trends", "engagement", "quality"],
)
def test_real_python_analysis(sample, module):
    data = analyze(sample, module)
    json.dumps(data, allow_nan=False)
    assert data["sample"]["videos"] == 4
    if module == "comparison":
        assert data["tables"]["分组对比"][0]["comparison_eligible"] is False
        assert any("门槛" in note for note in data["notes"])
    else:
        assert data["charts"]
    assert all("option" in chart for chart in data["charts"])
    if module == "correlation":
        assert data["test"]["coefficient"] == pytest.approx(1)
        assert data["test"]["n"] == 4
    if module == "engagement":
        assert data["viral_threshold"] == pytest.approx(385)


def test_missing_and_zero_engagement(sample):
    row = sample.get(Video, "BVTEST000001")
    row.shares = None
    second = sample.get(Video, "BVTEST000002")
    second.views = 0
    sample.commit()
    _, v = load_frames(sample)
    assert v.engagement_rate.isna().sum() == 2
    data = analyze(sample, "comparison", group="creator_size")
    assert data["tables"]["分组对比"][0]["engagement_n"] == 2


def test_wordcloud_and_danmaku_timeline(sample):
    sample.add(
        Comment(id="TEST_COMMENT", video_id="BVTEST000001", content="游戏攻略 游戏攻略 非常精彩")
    )
    sample.add(
        Danmaku(id="TEST_DM", video_id="BVTEST000001", content="游戏攻略", offset_seconds=12)
    )
    sample.commit()
    data = analyze(sample, "text")
    assert data["text_counts"] == {"comments": 1, "danmaku": 1}
    assert {chart["title"] for chart in data["charts"]} == {"观众在说什么：评论与弹幕分开对照", "内容节奏复盘：弹幕峰值有多少作品共同支撑？"}
    assert data["tables"]["高频词"]


def test_csv_export_and_figure(client, sample):
    row = sample.get(Video, "BVTEST000001")
    row.title = "=TEST_DANGEROUS_FORMULA"
    sample.commit()
    r = client.get("/api/export/videos?min_views=200")
    assert r.status_code == 200 and r.text.count("BVTEST") == 3
    r = client.get("/api/export/videos")
    assert "'=TEST_DANGEROUS_FORMULA" in r.text
    figure = client.get("/api/export-figure")
    assert figure.status_code == 200 and figure.content.startswith(b"\x89PNG")


def test_collection_endpoints_are_disabled(client, db):
    for path in ["/api/jobs", "/api/jobs/test/resume", "/api/auth/login", "/api/collection/progress"]:
        response = client.post(path, json={}) if path != "/api/collection/progress" else client.get(path)
        assert response.status_code == 410
    assert db.scalar(select(func.count()).select_from(Job)) == 0


def test_local_mutation_protection(client):
    assert (
        client.post(
            "/api/not-a-route", json={}, headers={"Origin": "https://untrusted.example"}
        ).status_code
        == 405
    )
    assert client.post("/api/not-a-route", data="a=b").status_code == 405


def test_chart_title_and_zoom_are_preserved():
    from backend.visualization.charts import bar, heatmap

    config = bar("TEST_TITLE", ["a", "b"], [1, 2])["option"]
    assert config["title"][0]["text"] == "TEST_TITLE"
    assert config["toolbox"]["show"] is True
    assert config["dataZoom"][0]["start"] == 0 and config["dataZoom"][0]["end"] == 100
    matrix = heatmap("TEST_MATRIX", ["a"], [[0, 0, 1]])["option"]
    assert matrix["visualMap"]["min"] == -1


def test_json_null_is_sql_null_and_does_not_erase_tags(db):
    upsert(db, Account, [dict(id=1, name="TEST_ONLY", tags=["测试标签"], source="test")])
    db.commit()
    upsert(db, Account, [dict(id=1, name="TEST_ONLY", tags=None, source="test")])
    db.commit()
    row = db.get(Account, 1)
    db.refresh(row)
    assert row.tags == ["测试标签"]
    upsert(db, Account, [dict(id=2, name="TEST_ONLY", tags=None, source="test")])
    db.commit()
    assert db.scalar(select(Account.tags.is_(None)).where(Account.id == 2)) is True


def test_unknown_follower_group_is_explicit(sample):
    row = sample.get(Account, 900001)
    row.followers = None
    sample.commit()
    data = analyze(sample, "comparison", group="creator_size")
    assert data["tables"]["分组对比"][0]["creator_size"] == "未知"


def test_boundary_date_and_followers_validation(client, sample):
    assert client.get("/api/videos?end=9999-12-31").json()["total"] == 4
    assert client.get("/api/accounts?min_followers=20&max_followers=10").status_code == 422


def test_histogram_handles_extreme_view_outliers(client, sample):
    row = sample.get(Video, "BVTEST000001")
    row.views = 10**12
    sample.commit()
    response = client.get("/api/export-figure?metric=views")
    assert response.status_code == 200 and response.content.startswith(b"\x89PNG")


def test_validity_audit_requires_real_partition_evidence(sample):
    from backend.utils.snapshot import audit

    first = audit(sample)
    assert first["valid_unique_videos"] == 0 and first["invalid_gaming_partition"] == 4
    for row in sample.scalars(select(Video)):
        row.gaming_evidence = "Bilibili search partition tid=17"
    sample.commit()
    second = audit(sample)
    assert second["valid_unique_videos"] == 4 and second["valid_unique_accounts"] == 1
    assert second["targets_met"] is False
    assert second["orphan_accounts"] == 0 and second["duration_range_seconds"] == [60, 240]


def test_empty_audit(db):
    from backend.utils.snapshot import audit

    report = audit(db)
    assert report["valid_unique_videos"] == 0 and report["valid_unique_accounts"] == 0
    assert report["duration_range_seconds"] is None


def test_audit_reads_owner_evidence_independently_of_analytics_frames(sample):
    from datetime import datetime, timezone
    from backend.utils.snapshot import audit

    for index, video in enumerate(sample.scalars(select(Video).order_by(Video.id))):
        video.enriched_at = datetime.now(timezone.utc) if index < 3 else None
        video.metadata_extra = (
            {"owner": {"mid": video.creator_id if index == 0 else 123}}
            if index < 2 else None
        )
    sample.commit()
    report = audit(sample)
    assert report["detail_owner_mismatches"] == 1
    assert report["detail_owner_evidence_missing"] == 1

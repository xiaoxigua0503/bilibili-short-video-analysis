"""Closed comment sections are local skips; actual access restrictions still stop."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import select

from backend.analytics.progress import collection_progress
from backend.crawler.client import AccessRestricted
from backend.crawler.texts import collect_comments, texts
from backend.database.models import Comment, Job, StageState, Video
from backend.schemas import JobConfig


def packet(oid, code=0, status=200):
    return dict(
        path="/x/v2/reply/wbi/main", params={"oid": str(oid)},
        code=code, status=status,
        data={"cursor": {"is_end": True, "mode": 3}, "replies": []},
    )


def test_closed_comments_skip_only_that_video_and_survive_resume(sample):
    config = JobConfig(mode="texts", collect_comments=True, collect_danmaku=False)
    job = Job(id=str(uuid4()), status="running", config=config.model_dump(), stats={}, checkpoint={})
    sample.add(job)
    videos = list(sample.scalars(select(Video).order_by(Video.id)))
    for index, video in enumerate(videos, 1):
        video.aid = index
    sample.add(Comment(id="TEST_PRESERVED", video_id=videos[0].id, content="TEST_ONLY"))
    sample.commit()
    client = SimpleNamespace(drain=AsyncMock(), load_comments=AsyncMock(), responses=[])
    visited = []

    async def detail(video_id, **kwargs):
        visited.append(video_id)
        video = sample.get(Video, video_id)
        client.responses.append(packet(video.aid, code=12061 if video.aid == 1 else 0))

    client.detail = detail
    messages = []
    run = lambda: asyncio.run(texts(client, sample, job, config, lambda *_: False, lambda db, j, msg: messages.append(msg)))
    run()
    assert visited == [v.id for v in videos]
    assert job.status == "running"  # No unresolved sources: worker can finish job.
    progress = sample.get(StageState, f"comments:{videos[0].id}")
    assert progress.status == "skipped" and progress.error is None
    assert progress.checkpoint["completion_reason"] == "comments_closed"
    assert progress.checkpoint["platform_code"] == 12061
    assert progress.checkpoint["selected_count"] == 1
    assert sample.get(Comment, "TEST_PRESERVED") is not None
    assert any("12061" not in m and "关闭评论区" in m for m in messages)
    stage = next(s for s in collection_progress(sample)["stages"] if s["stage"] == "comments")
    assert stage["skipped"] == 1 and stage["completed"] == 3 and stage["pending"] == 0
    run()
    asyncio.run(collect_comments(client, sample, videos[0], job, lambda *_: False))
    assert len(visited) == 4 and client.load_comments.await_count == 4


@pytest.mark.parametrize("code,status", [(12061, 403), (-101, 200), (0, 412), (0, 429)])
def test_real_access_restrictions_are_not_skipped(sample, code, status):
    video = sample.get(Video, "BVTEST000001")
    video.aid = 101
    sample.commit()
    client = SimpleNamespace(
        drain=AsyncMock(), load_comments=AsyncMock(), responses=[packet(101, code, status)],
    )
    with pytest.raises(AccessRestricted):
        asyncio.run(collect_comments(client, sample, video, None, lambda *_: False))
    assert sample.get(StageState, f"comments:{video.id}").status == "blocked"

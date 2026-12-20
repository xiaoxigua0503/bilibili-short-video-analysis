"""Comment sampling caps include replies and durable records from earlier runs."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import func, select

from backend.config import COMMENT_LIMIT
from backend.crawler.texts import collect_comments
from backend.database.models import Comment, StageState, Video
from backend.database.repository import upsert


@pytest.mark.parametrize("existing", [0, 49, 50, 75])
def test_comment_cap_bounds_batches_and_resumes_without_deleting_history(sample, existing):
    assert COMMENT_LIMIT == 50
    video = sample.get(Video, "BVTEST000001")
    video.aid = 101
    upsert(sample, Comment, [
        dict(id=str(i), video_id=video.id, content="TEST_ONLY")
        for i in range(1, existing + 1)
    ])
    sample.commit()
    # The first root is duplicated in two packets. Its nested replies count
    # toward the same cap, even when a single response exceeds the remaining slots.
    root = dict(
        rpid=1, oid=101, rcount=79, content={"message": "TEST_ONLY"},
        replies=[
            dict(rpid=i, oid=101, root=1, parent=1, content={"message": "TEST_ONLY"})
            for i in range(2, 81)
        ],
    )
    packet = dict(
        path="/x/v2/reply/wbi/main", status=200, code=0,
        params={"oid": "101"},
        data={"cursor": {"is_end": False, "mode": 3}, "replies": [root]},
    )
    client = SimpleNamespace(
        responses=[packet, packet], load_comments=AsyncMock(), drain=AsyncMock(),
    )
    asyncio.run(collect_comments(client, sample, video, None, lambda *_: False))
    total = sample.scalar(select(func.count(Comment.id)).where(Comment.video_id == video.id))
    assert total == max(existing, 50)
    progress = sample.get(StageState, f"comments:{video.id}")
    assert progress.status == "completed"
    assert progress.checkpoint["limit"] == 50
    assert progress.checkpoint["selected_count"] == total
    assert progress.checkpoint["completion_reason"] == "limit_reached"
    if existing >= 50:
        client.load_comments.assert_not_awaited()
    else:
        client.load_comments.assert_awaited_once()
        assert sample.scalar(select(func.count(Comment.parent_id))) > 0
    # Re-entering a completed sample must never load more comments.
    before = client.load_comments.await_count
    asyncio.run(collect_comments(client, sample, video, None, lambda *_: False))
    assert client.load_comments.await_count == before

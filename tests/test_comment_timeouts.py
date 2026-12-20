"""Browser timeouts preserve text checkpoints and cannot abort unrelated videos."""

import asyncio
import importlib
from collections import Counter
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from playwright.async_api import TimeoutError as BrowserTimeout
from sqlalchemy import select

from backend.crawler.client import AccessRestricted
from backend.database.models import Comment, Job, StageState
from backend.database.repository import upsert
from backend.schemas import JobConfig


@pytest.mark.parametrize("failures", [1, 2])
def test_timeout_resumes_committed_comments_and_continues_other_videos(
    sample, monkeypatch, failures
):
    module = importlib.import_module("backend.crawler.texts")
    config = JobConfig(mode="texts", collect_comments=True, collect_danmaku=False)
    job = Job(
        id=str(uuid4()),
        status="running",
        config=config.model_dump(),
        stats={},
        checkpoint={},
    )
    sample.add(job)
    sample.commit()
    calls = Counter()
    messages = []

    async def comments(client, db, video, job, stop):
        calls[video.id] += 1
        stage = module.state(db, "comments", video.id)
        if video.id == "BVTEST000001":
            upsert(
                db,
                Comment,
                [dict(id="TEST_PARTIAL", video_id=video.id, content="TEST_ONLY")],
            )
            stage.checkpoint = {
                **stage.checkpoint,
                "selected_count": 1,
                "ui_action": "comments.expand_reply",
            }
            db.commit()
            if calls[video.id] <= failures:
                raise BrowserTimeout("SECRET_COOKIE SECRET_URL SECRET_PAYLOAD")
            assert db.get(Comment, "TEST_PARTIAL") is not None
            assert stage.checkpoint["selected_count"] == 1
        stage.status, stage.error = "completed", None
        db.commit()

    class Client:
        drain = AsyncMock()
        detail = AsyncMock()
        pace = AsyncMock()

    monkeypatch.setattr(module, "collect_comments", comments)
    asyncio.run(
        module.texts(
            Client(),
            sample,
            job,
            config,
            lambda *_: False,
            lambda db, j, msg, level="INFO": messages.append(msg),
        )
    )
    assert calls["BVTEST000001"] == 2
    assert len(calls) == 4
    assert len(list(sample.scalars(select(Comment)))) == 1
    first = sample.get(StageState, "comments:BVTEST000001")
    assert first.checkpoint["timeout_count"] == failures
    assert first.checkpoint["last_timeout_action"] == "comments.expand_reply"
    assert first.status == ("completed" if failures == 1 else "failed")
    assert job.status == ("running" if failures == 1 else "paused")
    assert "SECRET" not in str(messages) and "SECRET" not in str(first.checkpoint)
    assert sample.get(StageState, "comments:BVTEST000004").status == "completed"


def test_access_denial_stops_source_without_timeout_retry(sample, monkeypatch):
    module = importlib.import_module("backend.crawler.texts")
    config = JobConfig(mode="texts", collect_comments=True, collect_danmaku=False)
    job = Job(
        id=str(uuid4()),
        status="running",
        config=config.model_dump(),
        stats={},
        checkpoint={},
    )
    sample.add(job)
    sample.commit()
    client = type(
        "Client",
        (),
        {
            "drain": AsyncMock(),
            "pace": AsyncMock(),
            "detail": AsyncMock(side_effect=AccessRestricted("HTTP 412")),
        },
    )()
    asyncio.run(
        module.texts(client, sample, job, config, lambda *_: False, lambda *_: None)
    )
    assert client.detail.await_count == 1
    assert job.status == "paused"
    assert sample.get(StageState, "comments:BVTEST000001").status == "blocked"


def test_comment_shadow_dom_replacement_keeps_node_identity(sample):
    """Use a real browser: the first matched node disappears just before clicking."""
    from types import SimpleNamespace

    from playwright.async_api import async_playwright

    from backend.crawler.texts import collect_comments
    from backend.database.models import Video

    video = sample.get(Video, "BVTEST000001")
    video.aid = 101
    sample.commit()

    def packet(rows):
        return dict(
            path="/x/v2/reply/wbi/main",
            status=200,
            code=0,
            params={"oid": "101"},
            data={"cursor": {"is_end": True, "mode": 3}, "replies": rows},
        )

    def row(identity, parent=0, count=0):
        return dict(
            rpid=identity,
            oid=101,
            parent=parent,
            root=parent,
            rcount=count,
            content={"message": "TEST_ONLY"},
        )

    async def run():
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True)
            page = await browser.new_page()
            client = SimpleNamespace(
                page=page,
                responses=[packet([row(1, count=1)])],
                drain=AsyncMock(),
                load_comments=AsyncMock(),
            )

            async def received():
                client.responses.append(packet([row(2, parent=1)]))

            await page.expose_function("received", received)
            await page.set_content("<bili-comments></bili-comments>")
            await page.evaluate("""() => {
                const outer = document.querySelector('bili-comments').attachShadow({mode:'open'});
                const thread = document.createElement('bili-comment-thread-renderer');
                thread.data = {rpid_str:'1'};
                outer.append(thread);
                thread.attachShadow({mode:'open'}).innerHTML =
                  '<button id="stale">下一页</button><button id="live" onclick="received()">下一页</button>';
            }""")

            async def pace():
                await page.locator("#stale").evaluate_all(
                    "(els) => els.forEach(e => e.remove())"
                )

            client.pace = pace
            await collect_comments(client, sample, video, None, lambda *_: False)
            assert sample.get(StageState, "comments:BVTEST000001").status == "completed"
            assert sample.get(Comment, "2").root_id == "1"
            await browser.close()

    asyncio.run(run())

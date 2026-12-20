"""Regression for the actual public danmaku NUL failure, in disposable PostgreSQL."""

import asyncio
import base64
import importlib
import json
from uuid import uuid4

import pytest
from sqlalchemy import insert, select
from sqlalchemy.exc import DataError

from backend.database.models import Comment, Danmaku, Job, StageState
from backend.database.repository import (
    database_error_summary,
    text_storage_record,
    upsert,
)
from backend.schemas import JobConfig


@pytest.mark.parametrize("model", [Comment, Danmaku])
def test_nul_display_preserves_original_public_text_and_json(sample, model):
    raw = "TEST_ONLY before\x00after ␀ literal"
    metadata = {
        "action": "TEST_ONLY a\x00b",
        "nested": ["x\x00y", {"value": 0}],
        "cid": "123",
    }
    row = {
        "id": "TEST_ONLY_NUL",
        "video_id": "BVTEST000001",
        "content": raw,
        "metadata_extra": metadata,
    }
    if model is Danmaku:
        row["offset_seconds"] = 0
    upsert(sample, model, [row])
    sample.commit()
    saved = sample.get(model, row["id"])
    assert saved.content == "TEST_ONLY before␀after ␀ literal"
    storage = saved.metadata_extra["_gamescope_storage"]
    assert storage["codec"] == "nul-control-picture-v1"
    assert base64.b64decode(storage["original_utf8_base64"]["content"]).decode() == raw
    original_meta = json.loads(
        base64.b64decode(storage["original_utf8_base64"]["metadata_extra"])
    )
    assert original_meta == metadata
    assert saved.metadata_extra["action"] == "TEST_ONLY a␀b"
    assert (
        row["content"] == raw and row["metadata_extra"] == metadata
    )  # source not mutated
    upsert(sample, model, [row])
    sample.commit()
    assert len(list(sample.scalars(select(model).where(model.id == row["id"])))) == 1


def test_encoding_keeps_prior_metadata_when_source_omits_it(sample):
    upsert(
        sample,
        Danmaku,
        [
            {
                "id": "TEST_KEEP_META",
                "video_id": "BVTEST000001",
                "content": "TEST_ONLY",
                "offset_seconds": 0,
                "metadata_extra": {"cid": "123", "part": 1},
            }
        ],
    )
    sample.commit()
    upsert(
        sample,
        Danmaku,
        [
            {
                "id": "TEST_KEEP_META",
                "video_id": "BVTEST000001",
                "content": "TEST\x00ONLY",
                "offset_seconds": 0,
            }
        ],
    )
    sample.commit()
    sample.expire_all()
    assert sample.get(Danmaku, "TEST_KEEP_META").metadata_extra["cid"] == "123"


def test_plain_text_and_missing_fields_are_unchanged():
    row = {
        "id": "123",
        "content": "TEST_ONLY 正常 ␀",
        "metadata_extra": None,
        "likes": None,
    }
    assert text_storage_record(Comment, row) is row
    error = DataError(
        "SECRET SQL", {"cookie": "SECRET_COOKIE"}, ValueError("SECRET_PAYLOAD")
    )
    summary = database_error_summary(error)
    assert "DataError" in summary and "SECRET" not in summary


def test_one_data_error_does_not_abort_other_videos_or_comments(sample, monkeypatch):
    module = importlib.import_module("backend.crawler.texts")
    config = JobConfig(
        mode="texts", collect_danmaku=True, collect_comments=True, max_items=100
    )
    job = Job(
        id=str(uuid4()),
        status="running",
        config=config.model_dump(),
        stats={},
        checkpoint={},
    )
    sample.add(job)
    sample.commit()
    visited = []

    async def dm(client, db, video, job, stop):
        visited.append(("danmaku", video.id))
        if video.id == "BVTEST000001":
            db.execute(
                insert(Danmaku).values(
                    id="X" * 41,
                    video_id=video.id,
                    content="TEST_ONLY_BAD_LENGTH",
                    offset_seconds=0,
                )
            )
        stage = module.state(db, "danmaku", video.id)
        stage.status = "completed"
        db.commit()

    async def comments(client, db, video, job, stop):
        visited.append(("comments", video.id))
        stage = module.state(db, "comments", video.id)
        stage.status = "completed"
        db.commit()

    class Client:
        async def drain(self):
            pass

        async def detail(self, *args, **kwargs):
            return {}

    monkeypatch.setattr(module, "collect_danmaku", dm)
    monkeypatch.setattr(module, "collect_comments", comments)
    messages = []
    asyncio.run(
        module.texts(
            Client(),
            sample,
            job,
            config,
            lambda *_: False,
            lambda db, job, message, level="INFO": messages.append(message),
        )
    )
    assert len(visited) == 8 and sum(source == "comments" for source, _ in visited) == 4
    failed = sample.get(StageState, "danmaku:BVTEST000001")
    assert failed.status == "failed" and "22001" in failed.error
    assert job.status == "paused" and job.stats["errors"] == 1
    assert "SECRET" not in str(messages)

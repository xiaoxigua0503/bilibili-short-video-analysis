"""Channel-first regression tests. Synthetic fixtures live only in a disposable PG schema."""

import asyncio
from contextlib import contextmanager
from uuid import uuid4
import pytest
from sqlalchemy import select, func
from backend.database.models import Job, Video, Account, Candidate, Archive, StageState
from backend.schemas import JobConfig
from backend.crawler import worker
from backend.crawler.channels import (
    qualify,
    profile_record,
    archive_payload,
    qualify_channel,
    enrich_channels,
)
from backend.crawler.texts import comment_records
from backend.analytics.progress import collection_progress


def archives(n=40, mid=900001):
    return [
        dict(
            bvid=f"BVTEST{i:06d}",
            aid=100 + i,
            mid=mid,
            title=f"TEST_ONLY {i}",
            created=1700000000 - i * 3600,
            play=100000-i,
            length="1:30",
            typeid=17,
            author="TEST_ONLY",
        )
        for i in range(1, n + 1)
    ]


class FakeBrowser:
    http_available = False
    denied = False
    pages = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    def __init__(self, *args, **kwargs):
        pass

    async def verify_session(self):
        return {"status": 200, "code": 0, "is_login": True}

    async def drain(self):
        pass

    async def search_channels(self, keyword, page):
        type(self).pages += 1
        return dict(
            page=page, numPages=1, result=[dict(mid=900001, uname="TEST_ONLY", videos=40)]
        ), "test-fixture"

    async def channel(self, mid, page=1):
        packets = [
            dict(
                path="/x/space/wbi/acc/info",
                status=200,
                code=0,
                params={"mid": str(mid)},
                data=dict(mid=mid, name="TEST_ONLY", face="test", level=6, jointime=0),
            )
        ]
        return packets, dict(
            status=200,
            code=-352 if self.denied else 0,
            params={"order": "click"},
            data=dict(
                list={"vlist": archives()[30 * (page - 1) : 30 * page]},
                page=dict(pn=page, ps=30, count=40),
            ),
        )

    async def detail(self, bvid, force_browser=False):
        i = int(bvid[-6:])
        return dict(
            videoData=dict(
                bvid=bvid,
                aid=100 + i,
                cid=1000 + i,
                tid=17,
                title="TEST_ONLY",
                duration=90,
                pubdate=1700000000 - i * 3600,
                tname="单机游戏",
                desc="test",
                pic="test",
                owner=dict(mid=900001, name="TEST_ONLY"),
                stat=dict(view=10, like=0, favorite=0, share=0, reply=0, danmaku=0, coin=0),
            ),
            upData={},
            tags=[],
        )


@pytest.fixture
def worker_env(db, monkeypatch, tmp_path):
    @contextmanager
    def session():
        yield db

    monkeypatch.setattr(worker, "SessionLocal", session)
    monkeypatch.setattr(worker, "HybridClient", FakeBrowser)
    (tmp_path / "logs").mkdir()
    monkeypatch.setattr(worker, "ROOT", tmp_path)
    FakeBrowser.denied = False
    FakeBrowser.pages = 0
    j = Job(
        id=str(uuid4()), config=JobConfig(keywords=["TEST_ONLY"], pages_per_keyword=3).model_dump()
    )
    db.add(j)
    db.commit()
    return j


def test_balanced_channel_pipeline(db, worker_env):
    asyncio.run(worker.process(worker_env.id))
    db.refresh(worker_env)
    assert worker_env.status == "paused"  # search exhausted, target still not met
    assert FakeBrowser.pages == 1
    assert db.scalar(select(func.count(Account.id))) == 1
    assert db.scalar(select(func.count(Video.id))) == 10
    assert db.scalar(select(func.count(Video.id)).where(Video.enriched_at.is_not(None))) == 10
    assert db.get(Candidate, 900001).status == "selected"
    p = collection_progress(db)
    assert p["channels_with_10"] == 1 and p["enriched_videos"] == 10 and not p["targets_met"]
    assert db.get(Account, 900001).created_at is None
    assert set(db.scalars(select(Video.id))) == {r["bvid"] for r in archives(10)}


def test_access_denied_retains_profile_and_resumes_without_duplicate_discovery(db, worker_env):
    FakeBrowser.denied = True
    asyncio.run(worker.process(worker_env.id))
    db.refresh(worker_env)
    assert worker_env.status == "blocked" and "-352" in worker_env.error
    assert db.scalar(select(func.count(Video.id))) == 0
    candidate = db.get(Candidate, 900001)
    db.refresh(candidate)
    assert candidate.profile["level"] == 6
    checkpoint = db.get(StageState, "video_list:900001")
    assert checkpoint.status == "blocked" and checkpoint.checkpoint == {}
    FakeBrowser.denied = False
    worker_env.status = "queued"
    db.commit()
    asyncio.run(worker.process(worker_env.id))
    assert FakeBrowser.pages == 1
    assert db.scalar(select(func.count(Video.id))) == 10


def test_pause_before_network_and_ignore_paused_job(db, worker_env):
    worker_env.stop_requested = True
    db.commit()
    asyncio.run(worker.process(worker_env.id))
    db.refresh(worker_env)
    assert worker_env.status == "paused" and FakeBrowser.pages == 0
    worker_env.stop_requested = False
    db.commit()
    asyncio.run(worker.process(worker_env.id))
    assert FakeBrowser.pages == 0


def test_optional_texts_cannot_bypass_balanced_metadata_gate(db, worker_env):
    worker_env.config = JobConfig(
        keywords=["TEST_ONLY"], mode="texts", collect_comments=True
    ).model_dump()
    db.commit()
    asyncio.run(worker.process(worker_env.id))
    db.refresh(worker_env)
    assert worker_env.status == "blocked" and "500" in worker_env.error


def test_qualification_excludes_long_non_gaming_and_picks_highest_views():
    rows = archives()
    rows[0]["length"] = "10:00"
    rows[1]["typeid"] = 201
    status, videos, evidence = qualify(rows, 900001, "TEST_ONLY", "原神", "test")
    assert status == "qualified" and len(videos) == 10
    assert [v["id"] for v in videos] == [r["bvid"] for r in rows[2:12]]
    assert videos[0]["likes"] if "likes" in videos[0] else True
    assert videos[0]["views"] == rows[2]["play"] and videos[0]["game"] is None
    assert evidence["gaming_ratio"] == 39 / 40


@pytest.mark.parametrize(
    "n,exhausted,status",
    [
        (9, True, "rejected"),
        (10, False, "pending"),
        (10, True, "qualified"),
        (30, False, "qualified"),
    ],
)
def test_qualification_minimum_and_exhaustion(n, exhausted, status):
    result, _, _ = qualify(archives(n), 900001, "TEST_ONLY", "test", "test", exhausted)
    assert result == status


def test_primarily_gaming_requires_content_evidence():
    rows = archives(30)
    for row in rows[:10]:
        row["typeid"] = 201
    assert qualify(rows, 900001, "TEST_ONLY", "原神", "test")[0] == "rejected"
    rows = archives(30)
    rows[1].pop("created")
    with pytest.raises(ValueError, match="发布时间"):
        qualify(rows, 900001, "TEST_ONLY", "原神", "test")


def test_collaboration_is_preserved_but_not_attributed_to_displayed_channel():
    from backend.crawler.channels import inventory_video

    rows = archives()
    rows[0]["mid"] = 999
    rows[0]["is_union_video"] = 1
    payload = archive_payload(rows[0], 900001)
    assert payload["mid"] == 999 and payload["is_union_video"] == 1
    assert inventory_video(payload, 900001, "TEST_ONLY", "test", "test") is None
    status, videos, _ = qualify(rows, 900001, "TEST_ONLY", "test", "test")
    assert status == "qualified" and len(videos) == 10
    assert videos[0]["id"] == rows[1]["bvid"]


def test_account_missing_is_not_zero():
    row = profile_record(1, dict(uname="TEST_ONLY", jointime=0, fans=0), "test")
    assert row["followers"] == 0
    assert row["total_likes"] is None and row["following"] is None and row["created_at"] is None


def test_comments_nested_parent_and_oid():
    data = dict(
        replies=[
            dict(
                rpid=1,
                oid=101,
                root=0,
                parent=0,
                rcount=2,
                content={"message": "TEST_ONLY root"},
                replies=[
                    dict(rpid=2, oid=101, root=1, parent=1, content={"message": "TEST_ONLY reply"}),
                    dict(
                        rpid=3, oid=101, root=1, parent=2, content={"message": "TEST_ONLY nested"}
                    ),
                ],
            ),
            dict(rpid=4, oid=999, content={"message": "WRONG VIDEO"}),
        ]
    )
    rows = comment_records(data, "BVTEST000001", 101, "test")
    assert len(rows) == 3 and rows[0]["parent_id"] is None
    assert rows[1]["parent_id"] == "1" and rows[2]["parent_id"] == "2" and rows[2]["root_id"] == "1"
    assert rows[0]["reply_count"] == 2 and rows[1]["likes"] is None


def test_candidates_never_inflate_research_counts(db, client):
    db.add(
        Candidate(id=1, name="TEST_ONLY", keyword="原神", source="test", profile={"videos": 200})
    )
    db.commit()
    p = collection_progress(db)
    assert p["candidates"] == 1 and p["accounts"] == 0 and p["videos"] == 0 and not p["targets_met"]
    assert all(row["percent"] is None for row in p["metadata"])
    assert client.get("/api/overview").json()["sample"] == dict(accounts=0, videos=0)


def test_fixed_balanced_targets():
    from pydantic import ValidationError
    config = JobConfig().model_dump()
    config["target_accounts"] = 501
    with pytest.raises(ValidationError):
        JobConfig.model_validate(config)


def test_paginated_inventory_checkpoint(db, worker_env):
    browser = FakeBrowser()

    async def two_pages(mid, page=1):
        packets, result = await FakeBrowser.channel(browser, mid, page)
        rows = archives(40)
        for r in rows[:25]:
            r["length"] = "20:00"
        result["data"]["list"]["vlist"] = rows[30 * (page - 1) : 30 * page]
        return packets, result

    browser.channel = two_pages
    candidate = Candidate(id=900001, name="TEST_ONLY", keyword="test", source="test", profile={})
    db.add(candidate)
    db.commit()
    asyncio.run(
        qualify_channel(browser, db, candidate, worker_env, lambda *args: None, lambda *args: False)
    )
    assert db.get(StageState, "video_list:900001").checkpoint["page"] == 2
    assert len(db.scalars(select(Archive)).all()) == 40
    assert set(db.scalars(select(Video.id))) == {r["bvid"] for r in archives()[25:35]}


def test_details_recheck_removes_ineligible_channel(db, worker_env):
    asyncio.run(worker.process(worker_env.id))
    candidate = db.get(Candidate, 900001)
    candidate.status = "qualified"
    db.get(Video, "BVTEST000001").enriched_at = None
    db.commit()
    browser = FakeBrowser()

    async def wrong(bvid):
        data = await FakeBrowser.detail(browser, bvid)
        data["videoData"]["tid"] = 201
        return data

    browser.detail = wrong
    asyncio.run(enrich_channels(browser, db, worker_env, lambda *args: None, lambda *args: False))
    assert (
        db.scalar(select(func.count(Video.id))) == 0
        and db.scalar(select(func.count(Account.id))) == 0
    )
    assert candidate.status == "rejected"


def test_target_gate_rejects_uneven_5000_video_dataset(db):
    """Equal total counts are insufficient: moving one video makes two channels invalid."""
    from sqlalchemy import insert, update
    from backend.database.models import utcnow

    moment = utcnow()
    evidence = {"eligible": 10, "gaming_ratio": 1.0}
    db.execute(
        insert(Candidate),
        [
            dict(id=i, name="TEST_ONLY", keyword="test", status="selected", source="test")
            for i in range(1, 501)
        ],
    )
    db.execute(
        insert(Account),
        [
            dict(id=i, name="TEST_ONLY", source="test", qualification=evidence, enriched_at=moment)
            for i in range(1, 501)
        ],
    )
    db.execute(
        insert(Video),
        [
            dict(
                id=f"BV{i:010d}",
                aid=i,
                cid=i,
                creator_id=(i - 1) // 10 + 1,
                title="TEST_ONLY",
                metadata_extra={"ranking": {"order":"click", "owner_mid":(i-1)//10+1, "eligible_rank":(i-1)%10+1, "views":100000-(i-1)%10}},
                duration=90,
                published_at=moment,
                category="单机游戏",
                views=0,
                likes=0,
                coins=0,
                favorites=0,
                shares=0,
                comments=0,
                danmaku=0,
                enriched_at=moment,
                source="test",
                url="test",
                gaming_evidence="tid=17",
            )
            for i in range(1, 5001)
        ],
    )
    db.commit()
    p = collection_progress(db)
    assert p["targets_met"] and p["channels_with_10"] == 500
    db.execute(update(Video).where(Video.id == "BV0000000001").values(likes=None))
    db.commit()
    p = collection_progress(db)
    assert (
        p["targets_met"] and p["video_details_collected"] == 5000 and p["enriched_videos"] == 4999
    )
    db.execute(update(Video).where(Video.id == "BV0000000001").values(creator_id=2))
    db.commit()
    p = collection_progress(db)
    assert (
        p["accounts"] == 500
        and p["videos"] == 5000
        and p["channels_with_10"] == 498
        and not p["targets_met"]
    )


def test_missing_legitimate_counter_does_not_block_text_priority_forever(db):
    """Successful detail processing and field completeness are separate measurements."""
    from backend.database.models import utcnow

    candidate = Candidate(
        id=900001, name="TEST_ONLY", keyword="test", status="selected", source="test"
    )
    account = Account(
        id=900001,
        name="TEST_ONLY",
        source="test",
        enriched_at=utcnow(),
        qualification={"eligible": 10, "gaming_ratio": 1.0},
    )
    db.add_all([candidate, account])
    db.flush()
    for row in archives(10):
        from backend.crawler.channels import inventory_video

        record = inventory_video(row, 900001, "TEST_ONLY", "test", "test")
        db.add(Video(**record, enriched_at=utcnow()))
    db.commit()
    p = collection_progress(db)
    assert p["video_details_collected"] == 10 and p["enriched_videos"] == 0
    assert not p["targets_met"]  # still below 500 channels; no invented counters


def test_danmaku_full_two_segment_coverage_and_cid_matching(sample):
    from types import SimpleNamespace
    from backend.database.models import Danmaku
    from backend.crawler.texts import collect_danmaku

    video = sample.get(Video, "BVTEST000001")
    video.duration = 500
    video.cid = 1001
    sample.commit()

    def packet(identity):
        element = bytes([8, identity, 16, 200, 1, 58, 4]) + b"TEST"
        return bytes([10, len(element)]) + element

    class Player:
        def __init__(self, client):
            self.client = client

        @property
        def first(self):
            return self

        async def count(self):
            return 1

        async def evaluate(self, *args):
            self.client.danmaku_packets.append(dict(oid="1001", segment="2", body=packet(124)))

    class Browser:
        def __init__(self):
            self.danmaku_packets = [
                dict(oid="1001", segment="1", body=packet(123)),
                dict(oid="9999", segment="1", body=packet(125)),
            ]
            self.page = SimpleNamespace(locator=lambda _: Player(self), wait_for_timeout=self.nop)

        async def nop(self, *args):
            pass

        async def pace(self):
            pass

        async def drain(self):
            pass

    asyncio.run(collect_danmaku(Browser(), sample, video, None, lambda *args: False))
    progress = sample.get(StageState, "danmaku:BVTEST000001")
    assert progress.status == "completed" and progress.checkpoint["segments"] == [1, 2]
    assert sample.get(Danmaku, "123") and sample.get(Danmaku, "124")
    assert sample.get(Danmaku, "125") is None


def test_success_response_with_unknown_reply_count_is_not_complete(sample):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from backend.crawler.texts import collect_comments
    from backend.database.models import Comment

    video = sample.get(Video, "BVTEST000001")
    video.aid = 101
    sample.commit()
    packet = dict(
        path="/x/v2/reply/wbi/main",
        code=0,
        status=200,
        params={"oid": "101"},
        data={
            "cursor": {"is_end": True},
            "replies": [
                {
                    "rpid": 1,
                    "oid": 101,
                    "root": 0,
                    "parent": 0,
                    "content": {"message": "TEST_ONLY unknown count"},
                }
            ],
        },
    )
    control = SimpleNamespace(element_handles=AsyncMock(return_value=[]))
    container = SimpleNamespace(
        get_by_text=lambda _: control,
        locator=lambda _: SimpleNamespace(count=AsyncMock(return_value=0)),
        scroll_into_view_if_needed=AsyncMock(),
        is_visible=AsyncMock(return_value=True),
    )
    page = SimpleNamespace(
        locator=lambda _: SimpleNamespace(first=container),
        evaluate=AsyncMock(),
        wait_for_timeout=AsyncMock(),
        mouse=SimpleNamespace(wheel=AsyncMock()),
    )
    browser = SimpleNamespace(
        responses=[packet],
        page=page,
        drain=AsyncMock(),
        load_comments=AsyncMock(),
        pace=AsyncMock(),
    )
    asyncio.run(collect_comments(browser, sample, video, None, lambda *args: False))
    progress = sample.get(StageState, "comments:BVTEST000001")
    assert progress.status == "blocked"
    assert progress.checkpoint["main_end"] and progress.checkpoint["unknown_reply_counts"] == ["1"]
    assert sample.get(Comment, "1").reply_count is None


def test_comment_reply_pagination_completes_only_after_all_known_replies(sample):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from backend.crawler.texts import collect_comments
    from backend.database.models import Comment

    video = sample.get(Video, "BVTEST000001")
    video.aid = 101
    sample.commit()
    root = dict(
        rpid=1,
        oid=101,
        root=0,
        parent=0,
        rcount=2,
        like=0,
        content={"message": "TEST_ONLY root"},
        replies=[dict(rpid=2, oid=101, root=1, parent=1, content={"message": "TEST_ONLY first"})],
    )
    browser = SimpleNamespace(
        responses=[
            dict(
                path="/x/v2/reply/wbi/main",
                code=0,
                status=200,
                params={"oid": "101"},
                data={"cursor": {"is_end": True}, "replies": [root]},
            )
        ],
        drain=AsyncMock(),
        load_comments=AsyncMock(),
        pace=AsyncMock(),
    )

    async def next_page(**kwargs):
        browser.responses.append(
            dict(
                path="/x/v2/reply/reply",
                code=0,
                status=200,
                params={"oid": "101", "root": "1"},
                data={
                    "replies": [
                        dict(
                            rpid=3,
                            oid=101,
                            root=1,
                            parent=2,
                            content={"message": "TEST_ONLY second nested"},
                        )
                    ]
                },
            )
        )

    control = SimpleNamespace(
        inner_text=AsyncMock(return_value="下一页"),
        evaluate=AsyncMock(return_value="root=1"),
        is_visible=AsyncMock(return_value=True),
        click=next_page,
        dispose=AsyncMock(),
    )
    controls = SimpleNamespace(element_handles=AsyncMock(return_value=[control]))
    container = SimpleNamespace(get_by_text=lambda _: controls)
    browser.page = SimpleNamespace(
        locator=lambda _: SimpleNamespace(first=container),
        evaluate=AsyncMock(),
        wait_for_timeout=AsyncMock(),
    )
    asyncio.run(collect_comments(browser, sample, video, None, lambda *args: False))
    assert sample.get(StageState, "comments:BVTEST000001").status == "completed"
    assert sample.scalar(select(func.count(Comment.id))) == 3
    assert sample.get(Comment, "3").parent_id == "2" and sample.get(Comment, "3").root_id == "1"


def test_multipart_danmaku_resumes_with_part_cid_and_whole_video_timeline(sample):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from backend.crawler.texts import collect_danmaku
    from backend.crawler.client import AccessRestricted
    from backend.database.models import Danmaku

    video = sample.get(Video, "BVTEST000001")
    video.duration = 500
    video.cid = 1001
    video.metadata_extra = {
        "videos": 2,
        "pages": [
            {"cid": 1001, "page": 1, "duration": 200},
            {"cid": 1002, "page": 2, "duration": 300},
        ],
    }
    sample.commit()

    def packet(identifier):
        element = bytes([8, identifier, 16, 200, 1, 58, 4]) + b"TEST"
        return bytes([10, len(element)]) + element

    class Browser:
        dm_restricted = None

        def __init__(self, deny=False):
            self.deny = deny
            self.visited = []
            self.danmaku_packets = [dict(oid="1001", segment="1", body=packet(123))]
            self.page = SimpleNamespace(wait_for_timeout=AsyncMock())

        async def navigate(self, url):
            self.visited.append(url)
            if self.deny:
                raise AccessRestricted("TEST_ONLY part2 restricted")
            self.danmaku_packets.append(dict(oid="1002", segment="1", body=packet(124)))

        async def drain(self):
            pass

        async def pace(self):
            pass

    first = Browser(deny=True)
    with pytest.raises(AccessRestricted):
        asyncio.run(collect_danmaku(first, sample, video, None, lambda *args: False))
    assert sample.get(Danmaku, "123") is not None
    assert sample.get(StageState, "danmaku:BVTEST000001").checkpoint["parts"]["1001"][
        "segments"
    ] == [1]
    resumed = Browser()
    asyncio.run(collect_danmaku(resumed, sample, video, None, lambda *args: False))
    assert sample.get(StageState, "danmaku:BVTEST000001").status == "completed"
    assert len(resumed.visited) == 1 and "?p=2" in resumed.visited[0]
    row = sample.get(Danmaku, "124")
    assert (
        row.offset_seconds == 200.2
        and row.metadata_extra["cid"] == "1002"
        and row.metadata_extra["part_offset_seconds"] == 0.2
    )
    assert sample.scalar(select(func.count(Danmaku.id))) == 2


@pytest.mark.parametrize(
    "metadata",
    [
        {"videos": 2},
        {"videos": 1, "pages": [{"cid": 1, "page": 1, "duration": 501}]},
        {
            "videos": 2,
            "pages": [
                {"cid": 1, "page": 1, "duration": 200},
                {"cid": 1, "page": 2, "duration": 300},
            ],
        },
        {"videos": 1, "pages": [{"page": 1, "duration": 500}]},
        {"videos": 1, "pages": [{"cid": 1, "page": 2, "duration": 500}]},
    ],
)
def test_danmaku_manifest_cannot_claim_unknown_part_coverage(metadata):
    from types import SimpleNamespace
    from backend.crawler.texts import danmaku_parts

    video = SimpleNamespace(cid=1, duration=500, metadata_extra=metadata)
    with pytest.raises(ValueError):
        danmaku_parts(video)


def test_view_ranking_filters_before_top_ten_not_publication_order():
    rows = archives()
    for i, row in enumerate(rows):
        row['created'] = 1700000000 + i * 3600  # Opposite order from views.
    rows[0]['length'] = '10:00'
    rows[1]['typeid'] = 201
    rows[2]['mid'] = 999
    status, videos, evidence = qualify(rows, 900001, 'TEST_ONLY', 'test', 'test')
    assert status == 'qualified' and len(videos) == 10
    assert [v['id'] for v in videos] == [r['bvid'] for r in rows[3:13]]
    assert [v['metadata_extra']['ranking']['eligible_rank'] for v in videos] == list(range(1,11))
    assert evidence['order'] == 'click'
    rows[4]['play'] = None
    with pytest.raises(ValueError, match='播放量'):
        qualify(rows, 900001, 'TEST_ONLY', 'test', 'test')


@pytest.mark.parametrize('total', [49, 50, 73])
def test_popular_comment_cap_counts_nested_replies_and_resume(sample, total):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from backend.crawler.texts import collect_comments
    from backend.database.models import Comment
    video = sample.get(Video, 'BVTEST000001')
    video.aid = 101
    sample.commit()
    root = dict(rpid=1, oid=101, root=0, parent=0, rcount=total-1,
                like=0, content={'message':'TEST_ONLY root'}, replies=[
        dict(rpid=i, oid=101, root=1, parent=1, rcount=0, like=0,
             content={'message':f'TEST_ONLY reply {i}'}) for i in range(2,total+1)
    ])
    browser = SimpleNamespace(
        responses=[dict(path='/x/v2/reply/wbi/main', code=0, status=200,
                        params={'oid':'101','mode':'3'}, data={'cursor':{'is_end':True,'mode':3},
                                                            'replies':[root,root]})],
        drain=AsyncMock(), load_comments=AsyncMock(),
    )
    asyncio.run(collect_comments(browser, sample, video, None, lambda *args:False))
    assert sample.scalar(select(func.count()).select_from(Comment)) == min(total,50)
    assert sample.scalar(select(func.count()).select_from(Comment).where(Comment.parent_id.is_not(None))) == min(total,50)-1
    progress=sample.get(StageState, 'comments:BVTEST000001')
    assert progress.status=='completed'
    assert progress.checkpoint['completion_reason']==('limit_reached' if total>=50 else 'accessible_exhausted')
    asyncio.run(collect_comments(browser, sample, video, None, lambda *args:False))
    assert sample.scalar(select(func.count()).select_from(Comment)) == min(total,50)


def test_eligible_rank_drift_requires_full_visible_inventory(db, worker_env):
    browser = FakeBrowser()
    rows = archives()
    rows[0]['play'] = 99980  # Eligible inversion: cached index differs from counters.
    async def pages(mid, page=1):
        packets, result = await FakeBrowser.channel(browser,mid,page)
        result['data']['list']['vlist'] = rows[30*(page-1):30*page]
        return packets,result
    browser.channel=pages
    db.add(Candidate(id=900001,name='TEST_ONLY',keyword='test',source='test',profile={}))
    db.commit()
    asyncio.run(qualify_channel(browser, db, db.get(Candidate,900001),worker_env,lambda *args:None,lambda *args:False))
    checkpoint=db.get(StageState,'video_list:900001').checkpoint
    assert checkpoint['full_scan'] and checkpoint['exhausted'] and checkpoint['page']==2
    assert set(db.scalars(select(Video.id))) == {r['bvid'] for r in rows[1:11]}


def test_ineligible_rank_drift_does_not_block_top_ten(db, worker_env):
    browser=FakeBrowser()
    rows=archives()
    rows[0].update(play=10,length='20:00')
    rows[1].update(play=20,length='20:00')
    async def pages(mid,page=1):
        packets,result=await FakeBrowser.channel(browser,mid,page)
        result['data']['list']['vlist']=rows[30*(page-1):30*page]
        return packets,result
    browser.channel=pages
    db.add(Candidate(id=900001,name='TEST_ONLY',keyword='test',source='test',profile={}))
    db.commit()
    asyncio.run(qualify_channel(browser,db,db.get(Candidate,900001),worker_env,lambda *args:None,lambda *args:False))
    checkpoint=db.get(StageState,'video_list:900001').checkpoint
    assert not checkpoint['full_scan'] and checkpoint['page']==1
    assert set(db.scalars(select(Video.id))) == {r['bvid'] for r in rows[2:12]}


def test_selected_video_can_incrementally_fill_public_stat_json(db, worker_env):
    from unittest.mock import AsyncMock
    asyncio.run(worker.process(worker_env.id))
    video=db.scalar(select(Video).order_by(Video.id))
    video.metadata_extra={k:v for k,v in video.metadata_extra.items() if k!='stat'}
    db.commit()
    browser=FakeBrowser()
    browser.detail=AsyncMock(wraps=browser.detail)
    asyncio.run(enrich_channels(browser,db,worker_env,lambda *args:None,lambda *args:False))
    db.refresh(video)
    assert browser.detail.await_count==1
    assert video.metadata_extra['stat']['like']==0
    assert video.metadata_extra['ranking']['order']=='click'


def test_login_failure_does_not_overwrite_previous_video_checkpoint(db, worker_env, monkeypatch, tmp_path):
    from backend.crawler.client import AccessRestricted

    path = tmp_path / 'saved-state.json'
    path.write_text('{}')
    monkeypatch.setattr(worker, 'STATE_PATH', path)
    async def expired(self):
        raise AccessRestricted('TEST_ONLY expired login -101')
    monkeypatch.setattr(FakeBrowser, 'verify_session', expired)
    previous = StageState(id='comments:BVTEST000001', stage='comments', scope='BVTEST000001', status='completed', checkpoint={'selected_count':50})
    db.add(previous)
    worker_env.checkpoint = {'stage':'comments', 'video':'BVTEST000001'}
    db.commit()
    asyncio.run(worker.process(worker_env.id))
    db.refresh(previous)
    db.refresh(worker_env)
    assert worker_env.status == 'blocked' and '-101' in worker_env.error
    assert previous.status == 'completed' and previous.error is None
    assert previous.checkpoint == {'selected_count':50}
    assert FakeBrowser.pages == 0

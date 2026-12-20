"""Recover ordinary UI scrolling without claiming unobserved text coverage."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from playwright.async_api import TimeoutError as BrowserTimeout
from backend.crawler.texts import collect_comments, collect_danmaku
from backend.database.models import StageState, Video


@pytest.mark.parametrize('receives_next_page', [True, False])
def test_comment_scroll_timeout_uses_wheel_before_reloading(sample, receives_next_page):
    video=sample.get(Video,'BVTEST000001')
    video.aid=101
    sample.commit()
    client=SimpleNamespace(responses=[],drain=AsyncMock(),load_comments=AsyncMock(),pace=AsyncMock())
    target=SimpleNamespace(scroll_into_view_if_needed=AsyncMock(side_effect=BrowserTimeout('TEST_ONLY unstable DOM')))
    threads=SimpleNamespace(count=AsyncMock(return_value=1),last=target)
    controls=SimpleNamespace(element_handles=AsyncMock(return_value=[]))
    container=SimpleNamespace(locator=lambda _:threads,get_by_text=lambda _:controls)
    async def wheel(*_):
        if receives_next_page:
            client.responses.append(dict(path='/x/v2/reply/wbi/main',status=200,code=0,params={'oid':'101'},data={'cursor':{'is_end':True,'mode':3},'replies':[]}))
    client.page=SimpleNamespace(locator=lambda _:SimpleNamespace(first=container),mouse=SimpleNamespace(wheel=AsyncMock(side_effect=wheel)),wait_for_timeout=AsyncMock())
    asyncio.run(collect_comments(client,sample,video,None,lambda *_:False))
    stage=sample.get(StageState,f'comments:{video.id}')
    assert stage.checkpoint['scroll_timeout_fallbacks']==1
    assert stage.status==('completed' if receives_next_page else 'blocked')
    client.page.mouse.wheel.assert_awaited_once()
    client.load_comments.assert_awaited_once()


@pytest.mark.parametrize('duration',[361,362,558])
def test_danmaku_seek_stays_inside_final_segment(sample,duration):
    video=sample.get(Video,'BVTEST000001')
    video.duration=duration
    video.cid=1001
    sample.commit()
    targets=[]
    client=SimpleNamespace(danmaku_packets=[dict(oid='1001',segment=1,body=b'')],dm_restricted=None,drain=AsyncMock(),pace=AsyncMock())
    async def seek(script,target):
        targets.append(target)
        # Model the actual player: seeking to/past the end cannot load segment 2.
        if 360<target<duration:
            client.danmaku_packets.append(dict(oid='1001',segment=2,body=b''))
    player=SimpleNamespace(count=AsyncMock(return_value=1),evaluate=seek)
    client.page=SimpleNamespace(locator=lambda _:SimpleNamespace(first=player),wait_for_timeout=AsyncMock())
    asyncio.run(collect_danmaku(client,sample,video,None,lambda *_:False))
    assert len(targets)==1 and 360<targets[0]<duration
    assert sample.get(StageState,f'danmaku:{video.id}').status=='completed'

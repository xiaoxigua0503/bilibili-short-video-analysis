"""Credential-free tests for verified session status, bounded retries and raw batch durability."""

import asyncio
import json
import stat
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest
from backend.crawler import client as module
from backend.crawler.client import HybridClient, AccessRestricted


@pytest.fixture
def auth_files(tmp_path, monkeypatch):
    state = tmp_path / "storage_state.json"
    state.write_text('{"cookies":[],"origins":[]}')
    monkeypatch.setattr(module, "STATE_PATH", state)
    return state


def test_state_file_alone_is_not_verified(auth_files):
    assert module.saved_session_status()["saved"]
    assert not module.saved_session_status()["verified"]


@pytest.mark.parametrize(
    "age,code,mtime_changed,verified",
    [
        (0, 0, False, True),
        (31, -101, False, False),
        (31, 0, False, False),
        (0, 0, True, False),
        (0, -101, False, False),
    ],
)
def test_verification_freshness_and_file_identity(auth_files, age, code, mtime_changed, verified):
    record = dict(
        status=200,
        code=code,
        is_login=True,
        state_mtime_ns=auth_files.stat().st_mtime_ns + (1 if mtime_changed else 0),
        checked_at=(datetime.now(timezone.utc) - timedelta(minutes=age)).isoformat(),
    )
    auth_files.with_name("session_status.json").write_text(json.dumps(record))
    assert module.saved_session_status()["verified"] is verified


@pytest.mark.parametrize("code,logged_in", [(0, True), (-101, False), (-403, False)])
def test_session_verification_only_saves_safe_summary(auth_files, code, logged_in):
    browser = HybridClient()
    browser.navigate = AsyncMock()
    browser.pace = AsyncMock()
    browser.page = SimpleNamespace(
        evaluate=AsyncMock(return_value=dict(status=200, code=code, is_login=logged_in))
    )
    if logged_in:
        result = asyncio.run(browser.verify_session())
        assert result["is_login"]
    else:
        with pytest.raises(AccessRestricted, match="会话验证失败"):
            asyncio.run(browser.verify_session())
    path = auth_files.with_name("session_status.json")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert set(json.loads(path.read_text())) == {
        "status",
        "code",
        "is_login",
        "checked_at",
        "state_mtime_ns",
    }


@pytest.mark.parametrize(
    "statuses,calls,restricted",
    [
        ([503, 200], 2, False),
        ([503, 503], 2, True),
        ([403], 1, True),
        ([412], 1, True),
        ([429], 1, True),
    ],
)
def test_navigation_retries_transient_only(statuses, calls, restricted):
    browser = HybridClient()
    browser.pace = AsyncMock()
    page = SimpleNamespace(
        goto=AsyncMock(side_effect=[SimpleNamespace(status=s) for s in statuses]),
        locator=lambda _: SimpleNamespace(
            inner_text=AsyncMock(return_value="TEST_ONLY public page")
        ),
    )
    browser.page = page
    if restricted:
        with pytest.raises(AccessRestricted):
            asyncio.run(browser.navigate("https://space.bilibili.com/123"))
    else:
        asyncio.run(browser.navigate("https://space.bilibili.com/123"))
    assert page.goto.await_count == calls


def test_successful_archive_batch_is_durable_before_validation(tmp_path, monkeypatch):
    (tmp_path / "data/raw").mkdir(parents=True)
    monkeypatch.setattr(module, "ROOT", tmp_path)
    row = {
        "bvid": "BVTEST000001",
        "mid": 1,
        "created": 1700000000,
        "length": "1:00",
        "typeid": 17,
        "title": "TEST_ONLY",
        "unrelated_private": "DO_NOT_SAVE",
    }
    response = SimpleNamespace(
        url="https://api.bilibili.com/x/space/wbi/arc/search?mid=1&pn=1&order=click&w_rid=DO_NOT_SAVE",
        status=200,
        json=AsyncMock(
            return_value={
                "code": 0,
                "data": {"page": {"pn": 1, "ps": 40, "count": 1}, "list": {"vlist": [row]}},
            }
        ),
    )
    browser = HybridClient()
    asyncio.run(browser._response(response))
    path = tmp_path / "data/raw/channel-1-click-page-1.json"
    result = json.loads(path.read_text())
    assert result["rows"][0]["bvid"] == "BVTEST000001"
    assert "DO_NOT_SAVE" not in path.read_text()
    assert "w_rid" not in str(browser.responses)


def test_detail_waits_for_delayed_public_pgc_redirect():
    browser = HybridClient()
    browser.navigate = AsyncMock()
    page = SimpleNamespace(url='https://www.bilibili.com/video/BVTEST000001')
    async def ready(*args, **kwargs):
        page.url = 'https://www.bilibili.com/bangumi/play/ep1'
    page.wait_for_function = AsyncMock(side_effect=ready)
    browser.page = page
    data = {'bvid':'BVTEST000001','owner':{'mid':1},'duration':108,'tid':171}
    browser.browser_json = AsyncMock(side_effect=[data,[{'tag_name':'TEST_ONLY'}]])
    result=asyncio.run(browser.detail('BVTEST000001',force_browser=True))
    assert result['videoData']==data and result['tags']==[{'tag_name':'TEST_ONLY'}]
    assert browser.browser_json.await_count==2
    assert 'bangumi' in page.wait_for_function.call_args.args[0]

import asyncio
import time
import json
from urllib.parse import urlencode, urlsplit, parse_qs
import httpx
from playwright.async_api import async_playwright
from backend.config import ROOT

STATE_PATH = ROOT / ".auth/storage_state.json"


class AccessRestricted(Exception):
    pass


def saved_session_status():
    """A state file is not proof of authentication; expose only a recent verification."""
    from datetime import datetime, timezone

    report = {
        "saved": STATE_PATH.exists(),
        "verified": False,
        "checked_at": None,
        "status": None,
        "code": None,
    }
    try:
        value = json.loads(STATE_PATH.with_name("session_status.json").read_text())
        checked = datetime.fromisoformat(value["checked_at"])
        same = value.get("state_mtime_ns") == STATE_PATH.stat().st_mtime_ns
        age = (datetime.now(timezone.utc) - checked).total_seconds()
        report.update(
            {
                "checked_at": value["checked_at"],
                "status": value.get("status"),
                "code": value.get("code"),
            }
        )
        report["verified"] = bool(
            same
            and 0 <= age < 1800
            and value.get("is_login") is True
            and value.get("status") == 200
            and value.get("code") == 0
        )
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return report


class HybridClient:
    """HTTP probe + normal browser navigation. No stealth, signatures or challenge solving."""

    def __init__(self, interval=5, headless=True, observer=None):
        self.interval = max(3, interval)
        self.headless = headless
        self.observer = observer
        self.last_request = 0
        self.events = []
        self.http_available = False
        self.tasks = set()
        self.capture_danmaku = False
        self.dm_restricted = None
        self.danmaku_packets = []
        self.responses = []

    async def pace(self):
        await asyncio.sleep(max(0, self.interval - (time.monotonic() - self.last_request)))
        self.last_request = time.monotonic()

    async def __aenter__(self):
        await self.pace()
        async with httpx.AsyncClient(timeout=20, trust_env=False) as http:
            try:
                r = await http.get("https://api.bilibili.com/x/web-interface/nav")
                self.http_available = r.status_code == 200 and r.json().get("code") in (0, -101)
                self.events.append(
                    {
                        "endpoint": "/x/web-interface/nav",
                        "status": r.status_code,
                        "transport": "httpx",
                    }
                )
            except (httpx.HTTPError, ValueError):
                self.events.append(
                    {"endpoint": "/x/web-interface/nav", "status": None, "transport": "httpx"}
                )
        self.pw = await async_playwright().start()
        try:
            self.browser = await self.pw.chromium.launch(headless=self.headless)
            self.context = await self.browser.new_context(
                storage_state=str(STATE_PATH) if STATE_PATH.exists() else None
            )
            # Context scope includes new tabs/popups. Only extract public, allowlisted responses.
            self.context.on("response", self._schedule_response)
            self.page = await self.context.new_page()
            return self
        except BaseException:
            await self.pw.stop()
            raise

    def _schedule_response(self, response):
        task = asyncio.create_task(self._response(response))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def _response(self, response):
        path = urlsplit(response.url).path
        if urlsplit(response.url).hostname != "api.bilibili.com":
            return
        if path.startswith("/x/v2/dm/") and path.endswith("/seg.so"):
            if self.capture_danmaku:
                self.events.append(
                    {"endpoint": path, "status": response.status, "transport": "browser"}
                )
                if response.status in (401, 403, 412, 429):
                    self.dm_restricted = response.status
                if response.status == 200:
                    try:
                        oid = parse_qs(urlsplit(response.url).query).get("oid", [None])[0]
                        query = parse_qs(urlsplit(response.url).query)
                        self.danmaku_packets.append(
                            {
                                "oid": oid,
                                "segment": query.get("segment_index", [None])[0],
                                "body": await response.body(),
                            }
                        )
                    except Exception:
                        return
            return
        allow = (
            "/x/web-interface/view",
            "/x/web-interface/wbi/search",
            "/x/web-interface/search",
            "/x/web-interface/card",
            "/x/space/wbi/acc/info",
            "/x/space/wbi/arc/search",
            "/x/space/arc/search",
            "/x/relation/stat",
            "/x/v2/reply",
            "/x/space/upstat",
            "/x/space/navnum",
        )
        if not path.startswith(allow):
            return
        try:
            data = await response.json()
            # Never log URLs with query strings, cookies, tickets, or response bodies.
            self.events.append(
                {
                    "endpoint": path,
                    "status": response.status,
                    "code": data.get("code"),
                    "transport": "browser",
                }
            )
            params = parse_qs(urlsplit(response.url).query)
            self.responses.append(
                {
                    "path": path,
                    "status": response.status,
                    "code": data.get("code"),
                    "params": {
                        k: v[0]
                        for k, v in params.items()
                        if k in {"mid", "pn", "ps", "order", "oid", "root", "next", "mode"}
                    },
                    "data": data.get("data") if data.get("code") == 0 else None,
                }
            )
            if (path.endswith("/arc/search") and data.get("code") == 0
                    and params.get("order", [None])[0] == "click"):
                result = data.get("data") or {}
                mid = params.get("mid", [""])[0]
                page = params.get("pn", ["1"])[0]
                if mid.isdigit() and page.isdigit():
                    rows = (result.get("list") or {}).get("vlist")
                    if isinstance(rows, list):
                        from datetime import datetime, timezone

                        allowed = {
                            "bvid",
                            "aid",
                            "mid",
                            "title",
                            "description",
                            "pic",
                            "created",
                            "pubdate",
                            "length",
                            "duration",
                            "typeid",
                            "tid",
                            "play",
                            "comment",
                            "video_review",
                            "author",
                            "is_union_video",
                            "is_charge_video",
                            "copyright",
                            "season_id",
                        }
                        snapshot = {
                            "source": f"https://space.bilibili.com/{mid}/upload/video",
                            "collected_at": datetime.now(timezone.utc).isoformat(),
                            "page": result.get("page"),
                            "order": "click",
                            "observed_fields": sorted({k for row in rows for k in row}),
                            "rows": [
                                {k: v for k, v in row.items() if k in allowed} for row in rows
                            ],
                        }
                        # Atomic replacement: an interrupted write never destroys the previous successful batch.
                        destination = ROOT / "data/raw" / f"channel-{mid}-click-page-{page}.json"
                        temporary = destination.with_suffix(".tmp")
                        temporary.write_text(
                            json.dumps(snapshot, ensure_ascii=False), encoding="utf-8"
                        )
                        temporary.replace(destination)
            if self.observer and data.get("code") == 0:
                await self.observer(path, data.get("data") or {})
        except Exception:
            return

    async def navigate(self, url):
        await self.pace()
        from playwright.async_api import TimeoutError as BrowserTimeout, Error as BrowserError

        for attempt in range(2):
            try:
                response = await self.page.goto(url, wait_until="domcontentloaded", timeout=45000)
                if response is not None and 500 <= response.status < 600 and attempt == 0:
                    self.events.append(
                        {
                            "endpoint": urlsplit(url).path,
                            "status": response.status,
                            "transient_retry": 1,
                        }
                    )
                    await self.pace()
                    continue
                if response is not None and 500 <= response.status < 600:
                    raise AccessRestricted(
                        f"平台页面暂时不可用 HTTP {response.status}；已达到一次网络重试上限，断点保留"
                    )
                break
            except BrowserError as error:
                transient = isinstance(error, BrowserTimeout) or any(
                    code in str(error)
                    for code in ("ERR_CONNECTION_RESET", "ERR_TIMED_OUT", "ERR_CONNECTION_CLOSED")
                )
                if not transient or attempt == 1:
                    raise
                self.events.append(
                    {
                        "endpoint": urlsplit(url).path,
                        "transient_retry": 1,
                        "error": type(error).__name__,
                    }
                )
                await self.pace()
        if response and response.status in (401, 403, 412, 429):
            raise AccessRestricted(f"浏览器访问受限 HTTP {response.status}；请稍后正常登录检查")
        body = await self.page.locator("body").inner_text(timeout=10000)
        if any(
            text in body[:1200] for text in ("完成验证", "访问权限不足", "请求过于频繁", "安全验证")
        ):
            raise AccessRestricted("平台要求安全验证；任务已停止，请在正常浏览器中人工处理")

    async def request_json(self, path, params):
        if not self.http_available:
            return None
        await self.pace()
        async with httpx.AsyncClient(timeout=20, trust_env=False) as http:
            try:
                response = await http.get("https://api.bilibili.com" + path, params=params)
                data = response.json() if response.status_code == 200 else {}
                self.events.append(
                    {
                        "endpoint": path,
                        "status": response.status_code,
                        "code": data.get("code"),
                        "transport": "httpx",
                    }
                )
                if response.status_code in (401, 403, 412, 429) or data.get("code") in (
                    -101,
                    -352,
                    -412,
                ):
                    self.http_available = False
                return data.get("data") if data.get("code") == 0 else None
            except (httpx.HTTPError, ValueError):
                self.http_available = False
                return None

    async def verify_session(self):
        """Ask Bilibili in the saved browser context; never expose account/cookie values."""
        from datetime import datetime, timezone

        if not STATE_PATH.exists():
            raise AccessRestricted("未找到本地认证状态；请先正常人工登录")
        await self.navigate("https://www.bilibili.com/")
        await self.pace()
        result = await self.page.evaluate("""async () => {
            const r = await fetch('https://api.bilibili.com/x/web-interface/nav', {credentials:'include'});
            const j = r.status === 200 ? await r.json() : {};
            return {status:r.status, code:j.code ?? null, is_login:j.data?.isLogin === true};
        }""")
        report = {
            **result,
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "state_mtime_ns": STATE_PATH.stat().st_mtime_ns,
        }
        destination = STATE_PATH.with_name("session_status.json")
        temporary = destination.with_suffix(".tmp")
        temporary.write_text(json.dumps(report), encoding="utf-8")
        temporary.chmod(0o600)
        temporary.replace(destination)
        if result.get("status") != 200 or result.get("code") != 0 or not result.get("is_login"):
            raise AccessRestricted(
                f"保存的登录会话验证失败：HTTP {result.get('status')}，code {result.get('code')}；未继续采集"
            )
        return report

    async def drain(self):
        if self.tasks:
            await asyncio.gather(*list(self.tasks), return_exceptions=True)

    async def search_channels(self, keyword, page):
        """Ordinary user search; only the requested typed page can advance a checkpoint."""
        from playwright.async_api import TimeoutError as BrowserTimeout

        source = "https://search.bilibili.com/upuser?" + urlencode(
            {"keyword": keyword, "page": page}
        )
        await self.navigate(source)
        try:
            await self.page.wait_for_function(
                "p => window.__pinia?.searchTypeResponse?.searchTypeResponse?.page === p",
                arg=page,
                timeout=20000,
            )
        except BrowserTimeout:
            raise AccessRestricted("UP 主搜索未返回指定页；请正常登录检查，断点保留")
        data = await self.page.evaluate("window.__pinia.searchTypeResponse.searchTypeResponse")
        if not isinstance(data.get("result"), list) and not (
            isinstance(data.get("numPages"), int) and data["numPages"] < page
        ):
            raise AccessRestricted("UP 主搜索结果结构变化，未推进断点")
        return data, source

    async def channel(self, mid, page=1):
        """Consume normal creator-page requests; never synthesize WBI signatures."""
        from playwright.async_api import TimeoutError as BrowserTimeout

        if page > 1 and (
            getattr(self, "channel_mid", None) != mid
            or getattr(self, "channel_page", 0) != page - 1
        ):
            packets, result = await self.channel(mid, 1)
            if result.get("code") != 0:
                return packets, result
            for step in range(2, page + 1):
                packets, result = await self.channel(mid, step)
                if result.get("code") != 0:
                    return packets, result
            return packets, result
        if page == 1 or getattr(self, "channel_mid", None) != mid:
            await self.drain()
            self.responses = []
        start = len(self.responses)
        if page == 1 or getattr(self, "channel_mid", None) != mid:
            await self.navigate(f"https://space.bilibili.com/{mid}/upload/video")
            self.channel_mid = mid
            await self.pace()
            await self.page.get_by_text("最多播放", exact=True).click(timeout=15000)
        else:
            # Public UI pagination triggers the platform's own permitted request.
            next_button = self.page.get_by_text("下一页", exact=True)
            if await next_button.count() != 1 or not await next_button.is_visible():
                raise AccessRestricted("未找到投稿列表下一页；保留列表断点供人工检查")
            await self.pace()
            await next_button.click()
        try:
            async with asyncio.timeout(25):
                while True:
                    await self.drain()
                    packets = self.responses[start:]
                    arcs = [
                        r
                        for r in packets
                        if r["path"].endswith("/arc/search")
                        and r["params"].get("mid") == str(mid)
                        and r["params"].get("pn", "1") == str(page)
                        and r["params"].get("order") == "click"
                    ]
                    if arcs:
                        self.channel_page = page
                        return packets, arcs[-1]
                    await asyncio.sleep(0.25)
        except (TimeoutError, BrowserTimeout):
            await self.drain()
            return self.responses[start:], {"code": None, "status": None, "data": None}

    async def browser_json(self, path, params):
        """Read an ordinary public API in the authenticated context; stop on denial."""
        url = "https://api.bilibili.com" + path + "?" + urlencode(params)
        await self.pace()
        result = await self.page.evaluate("""async url => {
            const r = await fetch(url, {credentials:'include'});
            let j = {}; try { j = await r.json(); } catch {}
            return {status:r.status, code:j.code ?? null, data:j.code===0 ? j.data : null};
        }""", url)
        self.events.append({"endpoint": path, "status": result["status"],
                            "code": result["code"], "transport": "browser"})
        if result["status"] != 200 or result["code"] != 0:
            raise AccessRestricted(
                f"公开元数据 {path} 不可读取：HTTP {result['status']}，code {result['code']}；停止该操作"
            )
        return result["data"]

    async def detail(self, bvid, force_browser=False):
        data = (
            None
            if force_browser
            else await self.request_json("/x/web-interface/view", {"bvid": bvid})
        )
        if isinstance(data, dict) and data.get("bvid") == bvid:
            tags = await self.request_json("/x/tag/archive/tags", {"bvid": bvid})
            if isinstance(tags, list):
                return {"videoData": data, "upData": {}, "tags": tags}
        await self.navigate(f"https://www.bilibili.com/video/{bvid}")
        await self.page.wait_for_function(
            "Boolean(window.__INITIAL_STATE__) || location.pathname.startsWith('/bangumi/')",
            timeout=15000,
        )
        if urlsplit(self.page.url).path.startswith("/bangumi/"):
            # Some public gaming trailers redirect to a PGC player which has no
            # __INITIAL_STATE__. Its public archive metadata still describes this BV.
            data = await self.browser_json("/x/web-interface/view", {"bvid": bvid})
            tags = await self.browser_json("/x/tag/archive/tags", {"bvid": bvid})
            return {"videoData": data, "upData": {}, "tags": tags if isinstance(tags, list) else []}
        return await self.page.evaluate(
            "({videoData:window.__INITIAL_STATE__.videoData, upData:window.__INITIAL_STATE__.upData, tags:window.__INITIAL_STATE__.tags})"
        )

    async def load_danmaku(self):
        # Only consume segments returned by the normal player. Never manufacture WBI signatures.
        await self.page.wait_for_timeout(5000)
        if self.tasks:
            await asyncio.gather(*list(self.tasks), return_exceptions=True)
        packets, self.danmaku_packets = self.danmaku_packets, []
        for packet in packets:
            if self.observer:
                await self.observer("/x/v2/dm/player/seg.so", packet)
        return bool(packets)

    async def load_comments(self):
        from playwright.async_api import TimeoutError as BrowserTimeout

        try:
            target = self.page.locator("#comment, bili-comments, .comment-container").first
            await target.wait_for(state="attached", timeout=8000)
            await target.scroll_into_view_if_needed(timeout=5000)
        except BrowserTimeout:
            await self.page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        await self.page.wait_for_timeout(3000)
        if self.tasks:
            await asyncio.gather(*list(self.tasks), return_exceptions=True)

    async def __aexit__(self, *args):
        if self.tasks:
            await asyncio.gather(*self.tasks, return_exceptions=True)
        await self.browser.close()
        await self.pw.stop()


async def manual_login():
    import fcntl

    lock = (ROOT / ".auth/login.lock").open("w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("已有登录浏览器打开，请在现有窗口中完成登录。")
        return
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False)
        context = await browser.new_context(
            storage_state=str(STATE_PATH) if STATE_PATH.exists() else None
        )
        page = await context.new_page()
        await page.goto("https://www.bilibili.com/", wait_until="domcontentloaded")
        print("请在打开的浏览器中正常登录。仅在登录成功后保存本地认证状态；按 Ctrl+C 取消。")
        for _ in range(240):
            await asyncio.sleep(3)
            try:
                result = await page.evaluate(
                    "async () => (await fetch('https://api.bilibili.com/x/web-interface/nav',{credentials:'include'})).json()"
                )
                if result.get("data", {}).get("isLogin"):
                    temporary = STATE_PATH.with_suffix(".tmp")
                    await context.storage_state(path=str(temporary))
                    temporary.chmod(0o600)
                    temporary.replace(STATE_PATH)
                    print("登录状态已安全保存。可恢复待登录任务。")
                    break
            except Exception:
                if page.is_closed():
                    break
        await browser.close()


async def verify_saved_session():
    async with HybridClient() as client:
        result = await client.verify_session()
        print(
            json.dumps(
                {k: v for k, v in result.items() if k != "state_mtime_ns"}, ensure_ascii=False
            )
        )

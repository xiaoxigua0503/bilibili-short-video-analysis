"""Nonempty UI workflows against an isolated PostgreSQL schema; no research writes."""

import asyncio
import csv
import io
import os
import subprocess
import sys
import time
import uuid

import httpx
from playwright.async_api import async_playwright, expect
from sqlalchemy import text

from backend.database.models import Base
from backend.database.session import engine

BASE = "http://127.0.0.1:8002"


async def settled(page):
    await page.wait_for_timeout(250)
    await page.wait_for_function(
        "!Array.from(document.querySelectorAll('main .state b')).some(e=>e.textContent==='加载中')",
        timeout=60000,
    )


async def check():
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page(viewport={"width": 1440, "height": 1000})
        page.set_default_timeout(60000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(BASE + "/comments", wait_until="networkidle")
        await page.locator("tbody tr").first.wait_for()
        assert await page.locator("tbody tr").count() == 20
        first = await page.locator("tbody tr").first.inner_text()
        await page.get_by_label("下一页", exact=True).click()
        await page.wait_for_load_state("networkidle")
        await settled(page)
        await expect(page.locator("tbody tr").first).not_to_have_text(first)
        await page.get_by_label("评论类型", exact=True).select_option("reply")
        await page.wait_for_load_state("networkidle")
        await settled(page)
        assert all(
            "回复" in text for text in await page.locator("tbody tr").all_inner_texts()
        )
        await page.get_by_role("button", name="重置筛选", exact=True).click()
        await page.get_by_label("排序字段", exact=True).select_option("likes")
        await page.get_by_label("排序方向", exact=True).select_option("asc")
        await page.wait_for_load_state("networkidle")
        await settled(page)
        await page.locator("tbody tr").first.click()
        dialog = page.get_by_role("dialog")
        await dialog.get_by_text(
            "展开已采集回复线程（含父 / 根 ID）", exact=True
        ).click()
        await dialog.locator("tbody tr").first.wait_for()
        assert await dialog.locator("tbody tr").count() == 41
        await dialog.get_by_role("link", name="关联视频", exact=True).click()
        await page.wait_for_load_state("networkidle")
        await settled(page)
        await (
            page.get_by_role("dialog")
            .get_by_role("link", name="创作者 · TEST_ONLY_UI")
            .click()
        )
        await page.wait_for_load_state("networkidle")
        await settled(page)
        await (
            page.get_by_role("dialog")
            .get_by_role("link", name="已采评论 41", exact=True)
            .click()
        )
        await page.wait_for_load_state("networkidle")
        await settled(page)
        assert "creator_id=900001" in page.url
        await page.get_by_label("搜索文本内容", exact=True).fill("root")
        await page.wait_for_timeout(700)
        await page.wait_for_load_state("networkidle")
        await settled(page)
        assert await page.locator("tbody tr").count() == 1
        export = await page.get_by_role(
            "link", name="导出筛选结果", exact=True
        ).get_attribute("href")
        response = await page.request.get(BASE + export)
        assert (
            len(
                list(
                    csv.DictReader(
                        io.StringIO((await response.text()).lstrip("\ufeff"))
                    )
                )
            )
            == 1
        )
        await page.goto(
            BASE + "/danmaku?min_offset=10&max_offset=100", wait_until="networkidle"
        )
        await page.locator("canvas").first.wait_for()
        assert await page.locator("tbody tr").count() > 0
        await page.locator("tbody tr").first.click()
        await page.wait_for_load_state("networkidle")
        await settled(page)
        assert "9007199254740993" in await page.get_by_role("dialog").inner_text()
        assert (
            await page.get_by_role("dialog")
            .get_by_role("link", name="平台原始页面", exact=False)
            .count()
            == 1
        )
        href = (
            await page.get_by_role("dialog")
            .get_by_role("link", name="平台原始页面", exact=False)
            .get_attribute("href")
        )
        assert "p=2&t=" in href
        await page.keyboard.press("Escape")
        await page.screenshot(
            path="logs/browser-assets-fixture-desktop.png", full_page=True
        )
        await page.set_viewport_size({"width": 390, "height": 844})
        for route in ["comments", "danmaku"]:
            await page.goto(BASE + "/" + route, wait_until="networkidle")
            await page.locator("tbody tr").first.wait_for()
            assert await page.evaluate(
                "document.documentElement.scrollWidth<=innerWidth"
            ), route
        await page.screenshot(
            path="logs/browser-assets-fixture-mobile.png", full_page=True
        )
        assert not errors, errors
        await browser.close()
        print(
            "PASS isolated PostgreSQL UI: text pagination, reply filter, sorting, expandable thread, video/account cross-navigation, debounced search, filtered CSV, danmaku timeline/details, desktop/mobile; no JS errors",
            flush=True,
        )


def main():
    schema = "test_ui_gamescope_" + uuid.uuid4().hex
    process = None
    with engine.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {schema}"))
    try:
        Base.metadata.create_all(
            engine.execution_options(schema_translate_map={None: schema})
        )
        with engine.begin() as conn:
            conn.execute(text(f"SET LOCAL search_path TO {schema},public"))
            conn.execute(
                text(
                    "INSERT INTO accounts(id,name,source,collected_at) VALUES(900001,'TEST_ONLY_UI','test',now())"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO videos(id,creator_id,title,duration,gaming_evidence,url,source,collected_at,comments,danmaku) VALUES('BVPERF000001',900001,'TEST_ONLY_VIDEO',60,'test','https://example.invalid','test',now(),300,500)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO comments(id,video_id,content,likes,parent_id,root_id,reply_count,source,collected_at,published_at) SELECT g::text,'BVPERF000001',CASE WHEN g=1001 THEN 'TEST_ONLY root' ELSE 'TEST_ONLY reply' END,g-1001,CASE WHEN g=1001 THEN NULL ELSE '1001' END,CASE WHEN g=1001 THEN NULL ELSE '1001' END,CASE WHEN g=1001 THEN 40 ELSE 0 END,'test',now()-g*interval '1 second',now() FROM generate_series(1001,1041)g"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO danmaku(id,video_id,content,offset_seconds,source,collected_at,published_at,metadata_extra) SELECT g::text,'BVPERF000001','TEST_ONLY_DANMAKU',60+g*4,'test',now(),now(),jsonb_build_object('cid','9007199254740993','mode',1,'color',16777215,'part',2,'part_offset_seconds',g*4) FROM generate_series(1,35)g"
                )
            )
        code = """import os\nfrom sqlalchemy.orm import Session\nfrom backend.main import app\nfrom backend.database.session import get_db,engine\nimport uvicorn\nscoped=engine.execution_options(schema_translate_map={None:os.environ['GAMESCOPE_UI_SCHEMA']})\ndef db():\n with Session(scoped) as session: yield session\napp.dependency_overrides[get_db]=db\nuvicorn.run(app,host='127.0.0.1',port=8002,log_level='warning')"""
        with open("logs/browser-assets-api.log", "w") as log:
            process = subprocess.Popen(
                [sys.executable, "-c", code],
                env={**os.environ, "GAMESCOPE_UI_SCHEMA": schema},
                stdout=log,
                stderr=log,
            )
        for _ in range(100):
            try:
                if (
                    httpx.get(BASE + "/api/assets/comments", timeout=2).status_code
                    == 200
                ):
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.2)
        asyncio.run(check())
    finally:
        if process:
            process.terminate()
            process.wait(timeout=30)
        with engine.begin() as conn:
            conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))


if __name__ == "__main__":
    main()

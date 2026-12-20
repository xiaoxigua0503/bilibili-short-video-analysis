"""Visual workspace smoke: per-chart insights, hidden explorers and responsive layout."""
import asyncio
import json
import os
from pathlib import Path
from playwright.async_api import async_playwright

BASE = os.environ.get('ANALYTICS_BASE_URL', 'http://127.0.0.1:8000')
ROUTES = ['', 'descriptive', 'correlation', 'comparison', 'trends', 'engagement', 'text', 'quality']

async def ready(page):
    await page.locator('h1').wait_for()
    await page.locator('.chart-panel').first.wait_for(timeout=120000)
    await page.wait_for_function("Array.from(document.querySelectorAll('.chart')).every(e => e.querySelector('canvas'))")
    await page.wait_for_timeout(550)
    assert not await page.get_by_text('暂时无法加载', exact=True).count()
    assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth'), page.url

async def main():
    errors, results = [], []
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        for width, height in [(1440, 1000), (390, 844)]:
            page = await browser.new_page(viewport={'width': width, 'height': height})
            page.on('pageerror', lambda error: errors.append(str(error)))
            for route in ROUTES:
                await page.goto(f'{BASE}/{route}')
                await ready(page)
                panels = await page.locator('.chart-panel').count()
                assert panels == await page.locator('.chart-insight').count(), route
                assert panels == await page.locator('.insight-meaning').count(), route
                assert panels == await page.locator('.insight-action').count(), route
                assert not await page.locator('.insight-evidence[open]').count()
                assert not await page.locator('.insight-metrics').first.is_visible()
                assert panels == await page.locator('.chart-data').count(), route
                assert not await page.locator('nav a[href="/insights"]').count()
                assert not await page.locator('nav a[href="/accounts"], nav a[href="/videos"], nav a[href="/comments"], nav a[href="/danmaku"]').count()
                assert not await page.get_by_text('计算说明', exact=True).count()
                assert not await page.get_by_text('分析结果', exact=True).count()
                await page.locator('.insight-evidence summary').first.click()
                assert await page.locator('.insight-metrics').first.is_visible()
                await page.locator('.insight-evidence summary').first.click()
                await page.locator('.chart-data summary').first.click()
                assert await page.locator('.chart-data[open] tbody tr').count() > 0
                assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth'), route
                await page.locator('.chart-data summary').first.click()
                await page.screenshot(path=f'logs/visual-{route or "overview"}-{width}.png', full_page=True)
                results.append({'route': route or 'overview', 'width': width, 'charts': panels})
                print('PASS', width, route or 'overview', panels, flush=True)
            if width == 1440:
                for route in ['accounts', 'videos', 'comments', 'danmaku', 'insights']:
                    await page.goto(f'{BASE}/{route}')
                    await ready(page)
                    assert await page.locator('h1').inner_text() == ('评论与弹幕分析' if route in ['comments', 'danmaku'] else '数据总览')
                await page.goto(f'{BASE}/correlation')
                await ready(page)
                await page.get_by_label('分析对象', exact=True).select_option('accounts')
                await ready(page)
                await page.get_by_label('分析方法', exact=True).select_option('pearson')
                await ready(page)
                async with page.expect_download() as event:
                    await page.get_by_role('link', name='导出分析报告', exact=True).click()
                download = await event.value
                assert download.suggested_filename == 'analysis-correlation.html'
                report = Path(await download.path()).read_text()
                assert '建议动作' in report and 'insight-meaning' in report and 'insight-evidence' in report
                for group in ['按账号', '按分区', '按创作者规模', '按时长']:
                    await page.goto(f'{BASE}/comparison')
                    await ready(page)
                    await page.get_by_role('button', name=group, exact=True).click()
                    await ready(page)
                    assert await page.locator('.chart-panel').count() == await page.locator('.chart-insight').count()
                await page.goto(f'{BASE}/descriptive?game=NO_SUCH_GAME')
                await page.get_by_text('没有可绘制的有效数据', exact=True).wait_for(timeout=120000)
                assert not await page.locator('.chart-panel').count()
                await page.goto(f'{BASE}/text?text_source=comments')
                await ready(page)
                assert await page.locator('.chart-panel').count() == 1
                await page.get_by_label('词频单位', exact=True).select_option('per_1000')
                await ready(page)
                assert '不是总条数' in await page.locator('.visual-heading').first.inner_text()
                assert await page.locator('.visual-scope').count() == 1
                await page.get_by_label('词频单位', exact=True).select_option('count')
                await ready(page)
                assert '原始词语出现次数' in await page.locator('.visual-heading').first.inner_text()
            else:
                await page.get_by_role('button', name='打开导航').click()
                assert await page.get_by_role('link', name='描述统计', exact=True).is_visible()
                assert not await page.get_by_role('link', name='视频数据库', exact=True).count()
                await page.get_by_role('link', name='描述统计', exact=True).click()
                await ready(page)
            await page.close()
        await browser.close()
    assert not errors, errors
    Path('logs/visual-checks.json').write_text(json.dumps({'checks': results, 'js_errors': errors}, ensure_ascii=False, indent=2))

if __name__ == '__main__':
    asyncio.run(main())

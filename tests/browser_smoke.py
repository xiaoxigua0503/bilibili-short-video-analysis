"""Analysis-only site: real dataset, desktop/mobile, filters, dialogs and exports."""
import asyncio
import json
from pathlib import Path
from playwright.async_api import async_playwright

BASE='http://127.0.0.1:8000'
ROUTES=[('', '数据总览'),('descriptive','描述统计'),('correlation','相关性分析'),('comparison','对比分析'),('trends','时间趋势'),('engagement','传播与互动分析'),('text','评论与弹幕分析'),('quality','数据质量')]

async def ready(page):
    await page.wait_for_function("!Array.from(document.querySelectorAll('b')).some(e => e.textContent === '加载中')", timeout=120000)
    await page.wait_for_timeout(250)
    assert not await page.get_by_text('暂时无法加载',exact=True).count()
    assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth'), page.url

async def main():
    errors=[]
    results=[]
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(headless=True)
        for width,height in [(1440,1000),(390,844)]:
            page=await browser.new_page(viewport={'width':width,'height':height})
            page.on('pageerror',lambda e:errors.append(str(e)))
            for path,title in ROUTES:
                await page.goto(f'{BASE}/{path}')
                await page.get_by_role('heading',name=title,exact=True,level=1).wait_for()
                await ready(page)
                assert not await page.locator('nav a[href="/collection"], nav a[href="/research"]').count()
                body = await page.locator('body').inner_text()
                for removed in ['现有数据分析 · 不再采集', '所有记录均来自真实采集', '数据范围与作业要求', '当前样本要点', '热门评论样本包含回复', '处理：Pandas / NumPy', '平台累计值按频道', '置信度', '上下文推定', '游戏识别口径', '游戏识别证据覆盖', '课程要求', '分析结果', '计算说明']:
                    assert removed not in body, (path, removed)
                results.append({'route':path or 'overview','width':width,'charts':await page.locator('canvas').count()})
                print('PASS',width,path or 'overview',flush=True)
            await page.goto(BASE)
            await ready(page)
            await page.screenshot(path=f'logs/analysis-overview-{width}.png',full_page=True)
            if width==1440:
                await page.goto(f'{BASE}/correlation')
                await ready(page)
                await page.get_by_label('分析对象',exact=True).select_option('accounts')
                await ready(page)
                assert '粉丝数' in await page.locator('main').inner_text()
                await page.get_by_label('分析方法',exact=True).select_option('pearson')
                await ready(page)
                async with page.expect_download() as event:
                    await page.get_by_role('link',name='导出分析报告',exact=True).click()
                download=await event.value
                assert download.suggested_filename=='analysis-correlation.html'
                await page.goto(f'{BASE}/comparison')
                await page.get_by_role('button',name='按账号',exact=True).click()
                await ready(page)
                await page.goto(f'{BASE}/text?text_source=comments')
                await ready(page)
                assert await page.locator('canvas').count()>=2
                await page.screenshot(path='logs/analysis-text.png',full_page=True)
                for hidden in ['accounts', 'videos', 'comments', 'danmaku']:
                    await page.goto(f'{BASE}/{hidden}')
                    await ready(page)
                    assert not await page.get_by_role('heading', name='视频数据库', exact=True).count()
                await page.goto(f'{BASE}/descriptive?q=NO_SUCH_VIDEO_902109')
                await ready(page)
                assert await page.get_by_text('没有可绘制的有效数据', exact=True).count()
                for old in ['collection','research']:
                    await page.goto(f'{BASE}/{old}')
                    await page.get_by_role('heading',name='数据总览',exact=True).wait_for()
            else:
                await page.get_by_role('button',name='打开导航').click()
                await page.get_by_role('link',name='描述统计',exact=True).click()
                await page.get_by_role('heading',name='描述统计',exact=True).wait_for()
            await page.close()
        await browser.close()
    assert not errors,errors
    Path('logs/browser-results.json').write_text(json.dumps({'checks':results,'js_errors':errors},ensure_ascii=False,indent=2))

if __name__=='__main__':asyncio.run(main())

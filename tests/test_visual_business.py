"""Business readings stay local to visuals and use the right cohort and behavior."""

import json

import pytest
from sqlalchemy import select

from backend.analytics.service import analyze, load_frames
from backend.database.models import Account, Danmaku, Video
from backend.visualization.report import render_report


@pytest.fixture
def business_sample(sample):
    for i in range(5):
        sample.add(Account(id=900002 + i, name=f'TEST_BUSINESS_{i}', followers=10000, source='test'))
    sample.flush()
    profiles = [('REACH', 1000, 10), ('LIKES', 500, 200), ('SAVES', 300, 3)]
    for game, views, likes in profiles:
        for i in range(30):
            favorites, shares, coins = [(45, 0, 0), (0, 45, 0), (0, 0, 45)][i % 3] if game == 'SAVES' else (1, 1, 1)
            sample.add(Video(id=f'TEST_{game}_{i}', creator_id=900002 + i % 5,
                title='TEST_BUSINESS', game=game, views=views, likes=likes,
                favorites=favorites, shares=shares, coins=coins, comments=1, danmaku=1,
                duration=60, source='test', gaming_evidence='test', url='https://www.bilibili.com/'))
    for i in range(10):
        sample.add(Video(id=f'TEST_THIN_{i}', creator_id=900002 + i % 3,
            title='TEST_BUSINESS', game='THIN', views=100000, likes=100000,
            favorites=20000, shares=20000, coins=20000, comments=1, danmaku=1,
            duration=60, source='test', gaming_evidence='test', url='https://www.bilibili.com/'))
    sample.commit()
    return sample


@pytest.mark.parametrize('module', ['overview', 'descriptive', 'correlation', 'comparison', 'trends', 'engagement', 'text', 'quality'])
def test_each_visible_chart_has_business_meaning_and_next_action(sample, module):
    result = analyze(sample, module)
    for chart in result['charts']:
        note = chart['insight']
        assert note['meaning'] and note['action']
        assert note['observations'] is not None and note['metrics']
        if module != 'quality':
            assert '个案复盘' in note['headline']  # Four videos do not justify general strategy.
    json.dumps(result, allow_nan=False)


def test_visuals_separate_reach_total_engagement_and_save_share_coin(business_sample):
    result = analyze(business_sample, 'comparison')
    charts = {chart['title']: chart for chart in result['charts']}
    actions = charts['内容机会地图：覆盖与行动一起选']
    assert 'REACH' in actions['insight']['headline']
    assert 'SAVES' in actions['insight']['headline']
    row = next(row for row in actions['data'] if row['分组'] == 'SAVES')
    # Each individual event median is zero, but the per-video combined rate is 150.
    assert row['收藏分享投币/千播放'] == 150
    assert row['典型视频年龄/天'] is None  # Never invent exposure age.
    assert 'THIN' not in actions['insight']['headline']
    assert actions['insight']['metrics'][2]['value'] == '30 / 5'
    assert next(r for r in actions['data'] if r['分组'] == 'LIKES')['收藏分享投币/千播放'] == 6
    assert len(result['charts']) == 1  # No age metadata: no manufactured peer benchmark.


def test_missing_events_do_not_become_zero_or_inflate_action_sample(business_sample):
    business_sample.get(Video, 'TEST_SAVES_0').coins = None
    business_sample.get(Video, 'TEST_SAVES_1').views = 0
    business_sample.commit()
    _, frame = load_frames(business_sample)
    assert frame.loc[frame.id == 'TEST_SAVES_0', 'save_share_coin_per_1000'].isna().all()
    assert frame.loc[frame.id == 'TEST_SAVES_1', 'save_share_coin_per_1000'].isna().all()
    result = analyze(business_sample, 'comparison')
    row = next(row for row in result['tables']['分组对比'] if row['game'] == 'SAVES')
    assert row['save_share_coin_n'] == 28 and row['save_share_coin_creators'] == 5


def test_creator_concentration_is_not_confused_with_total_reach(business_sample):
    result = analyze(business_sample, 'engagement')
    chart = next(chart for chart in result['charts'] if chart['title'] == '创作者筛选：典型覆盖 × 单条依赖')
    assert {s['name'] for s in chart['option']['series']} == {'较低单条依赖', '较高单条依赖'}
    points = [point for series in chart['option']['series'] for point in series['data']]
    assert len(points) == len(chart['data'])
    assert max(point['symbolSize'] for point in points) <= 14
    for row in chart['data']:
        frame = business_sample.scalars(select(Video).where(Video.creator_id == int(row['账号ID']))).all()
        known = [video.views for video in frame if video.views is not None]
        assert row['最高单条播放贡献 %'] == pytest.approx(max(known) / sum(known) * 100)


def test_timeline_exposure_uses_only_valid_danmaku_videos_and_keeps_endpoints(sample):
    sample.add_all([
        Danmaku(id='BUSINESS_END', video_id='BVTEST000001', content='测试', offset_seconds=60),
        Danmaku(id='BUSINESS_MIDDLE', video_id='BVTEST000002', content='测试', offset_seconds=60),
        Danmaku(id='BUSINESS_OUTSIDE', video_id='BVTEST000002', content='测试', offset_seconds=121),
    ])
    sample.commit()
    result = analyze(sample, 'text')
    rows = result['tables']['弹幕按秒明细']
    point = next(row for row in rows if row['分组'] == '60')
    assert point['弹幕条数'] == 2
    assert point['时长覆盖该区间的已采视频'] == 2
    assert point['每可覆盖视频已采弹幕'] == 1
    assert sum(row['弹幕条数'] for row in rows) == 2
    progress = next(c for c in result['charts'] if '内容节奏复盘' in c['title'])
    assert sum(row['danmaku'] for row in progress['data']) == 2
    assert all(row['videos'] == 2 for row in progress['data'])
    scoped = analyze(sample, 'text', text_video='BVTEST000001')
    assert sum(row['弹幕条数'] for row in scoped['tables']['弹幕按秒明细']) == 1


def test_business_copy_and_collapsible_evidence_are_exported_and_escaped(sample):
    result = analyze(sample, 'descriptive')
    result['charts'][0]['insight']['meaning'] = '<script>unsafe()</script>'
    html = render_report(result)
    assert '&lt;script&gt;unsafe()&lt;/script&gt;' in html
    assert '<script>unsafe()</script>' not in html
    assert html.count("class='insight-evidence'") == len(result['charts'])
    assert html.count("class='insight-action'") == len(result['charts'])
    assert '建议动作' in html


def test_retired_business_endpoint_is_not_kept_as_a_second_strategy_source(client, sample):
    assert client.get('/api/insights').status_code == 404

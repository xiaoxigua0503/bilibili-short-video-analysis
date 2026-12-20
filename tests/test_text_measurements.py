"""Prevent text record counts, token frequencies and platform counters mixing."""

import pytest

from backend.analytics.service import analyze
from backend.database.models import Comment, Danmaku
from backend.visualization.report import render_report


@pytest.fixture
def texts(sample):
    sample.add(Comment(id='UNITS_C',video_id='BVTEST000001',content='游戏攻略 游戏攻略'))
    sample.add_all([Danmaku(id=f'UNITS_D{i}',video_id='BVTEST000001',content='游戏攻略',offset_seconds=10) for i in range(10)])
    sample.commit()
    return sample


def test_raw_frequency_is_default_and_density_keeps_both_sources_denominators(texts):
    raw=analyze(texts,'text')
    normalized=analyze(texts,'text',text_metric='per_1000')
    assert raw['text_metric']=='count'
    assert raw['charts'][0]['data']==normalized['charts'][0]['data']
    for chart,expected in [(raw['charts'][0],(2,10)),(normalized['charts'][0],(2000,1000))]:
        for series,value in zip(chart['option']['series'],expected):
            point=next(p for p in series['data'] if p[1]=='攻略')
            assert point[0]==value
            assert series['encode']['tooltip']==[2,3,4]
        assert chart['dataScope']
    assert '原始' in raw['charts'][0]['option']['title'][0]['subtext']
    assert '不是总条数' in normalized['charts'][0]['option']['title'][0]['subtext']


def test_platform_counts_are_distinct_from_collected_texts_and_exported(texts):
    r=analyze(texts,'text')
    sources={s['source']:s for s in r['text_sources']}
    assert sources['comments']['stored_records']==1
    assert sources['comments']['platform_events']==20
    assert sources['danmaku']['stored_records']==10
    assert sources['danmaku']['platform_events']==30
    assert sources['danmaku']['valid_progress_records']==10
    assert sources['danmaku']['excluded_progress_records']==0
    assert sources['danmaku']['platform_positive_without_text']==3
    assert sources['comments']['platform_positive_without_text']==3
    assert isinstance(sources['danmaku']['platform_events'],int)
    html=render_report(r)
    assert '平台累计计数 30 次' in html and '已存原始文本 10 条' in html
    assert '不是弹幕总条数' in html
    quality=analyze(texts,'quality')
    tasks={r['分析任务']:r for r in quality['charts'][0]['data']}
    assert tasks['完整互动构成']['可用 %']==100
    assert tasks['评论文本复盘']['可用 %']==25
    assert tasks['弹幕文本复盘']['可用 %']==25


def test_bvid_scope_changes_report_sample_in_addition_to_text_counts(texts):
    r=analyze(texts,'text',text_video='BVTEST000001')
    assert r['sample']=={'accounts':1,'videos':1}
    assert all(s['covered_videos']==1 for s in r['text_sources'])
    assert r['text_sources'][0]['platform_events']==2
    assert '1 个账号 / 1 条视频' in render_report(r)
    empty=analyze(texts,'text',text_video='BVNOTHERE001')
    assert empty['sample']=={'accounts':0,'videos':0}
    assert empty['charts']==[]


def test_invalid_offsets_are_accounted_for_without_becoming_valid_progress(sample):
    sample.add_all([Danmaku(id='UNITS_BAD1',video_id='BVTEST000001',content='游戏',offset_seconds=-1),
                    Danmaku(id='UNITS_BAD2',video_id='BVTEST000001',content='游戏',offset_seconds=61)])
    sample.commit()
    r=analyze(sample,'text')
    d=next(s for s in r['text_sources'] if s['source']=='danmaku')
    assert d['stored_records']==2 and d['valid_progress_records']==0 and d['excluded_progress_records']==2
    assert not any('内容节奏' in c['title'] for c in r['charts'])


def test_api_unit_controls_are_validated_and_preserved(client,texts):
    raw=client.get('/api/analytics/text').json()
    normalized=client.get('/api/analytics/text?text_metric=per_1000').json()
    assert raw['text_metric']=='count' and normalized['text_metric']=='per_1000'
    assert raw['charts'][0]['option']['series'][0]['data'][0][0]==2
    assert normalized['charts'][0]['option']['series'][0]['data'][0][0]==2000
    assert client.get('/api/analytics/text?text_metric=invalid').status_code==422

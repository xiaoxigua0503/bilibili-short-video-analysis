"""Guard the joined cohorts and descriptive peer benchmarks behind decisions."""

import numpy as np
import pandas as pd
import pytest

from backend.analytics.decision_views import matched_reach, opportunity, peer_view, profile, SIZE_LABELS, size_band
from backend.analytics.service import analyze
from backend.database.models import Comment, Danmaku


def cohorts(spec):
    rows = []
    for game, followers, views, n in spec:
        for i in range(n):
            rows.append(dict(id=f'{game}-{followers}-{i}', creator_id=f'{game}-{followers}-{i%5}', name=game,
                game=game, followers=followers, views=views, age_days=400,
                save_share_coin_per_1000=10, duration=60))
    return pd.DataFrame(rows)


def test_peer_comparison_removes_creator_size_mix_without_claiming_causality():
    f = cohorts([('A', 100000, 10000, 20), ('A', 1000, 100, 10),
                 ('B', 100000, 10000, 10), ('B', 1000, 100, 20)])
    raw = {r['分组']: r for r in opportunity(f)['data']}
    assert raw['A']['典型播放'] == 10000 and raw['B']['典型播放'] == 100
    rows, keys = matched_reach(f)
    assert keys == ['粉丝档', '年龄档']
    assert len(rows) == 2
    for row in rows:
        assert row['同条件播放倍数'] == 1
        assert row['偏弱作品倍数'] == row['较好作品倍数'] == 1
        assert row['匹配覆盖 %'] == 100 and row['可展示']


def test_target_group_cannot_be_its_own_reference_and_unknown_age_is_not_a_stratum():
    f = cohorts([('A', 10000, 10000, 100), ('B', 10000, 100, 10)])
    rows, _ = matched_reach(f)
    by_name = {r['分组']: r for r in rows}
    assert by_name['A']['同条件播放倍数'] == 100
    assert by_name['B']['同条件播放倍数'] == .01
    f['age_days'] = np.nan
    assert matched_reach(f)[0] == []
    assert peer_view(f) == (None, [])


def test_sparse_peer_pools_and_low_matching_coverage_do_not_create_recommendations():
    f = cohorts([('A', 10000, 1000, 30), ('B', 10000, 100, 10)])
    f.loc[(f.game == 'A') & (f.index < 20), 'age_days'] = np.nan
    rows, _ = matched_reach(f)
    row = next(r for r in rows if r['分组'] == 'A')
    assert row['可匹配视频'] == 10 and row['匹配覆盖 %'] == pytest.approx(100/3)
    assert not row['可展示']
    # At least 10 peer videos and 3 distinct peer accounts are required.
    f.loc[f.game == 'B', 'creator_id'] = 'only-one-peer'
    assert not any(r['分组'] == 'A' for r in matched_reach(f)[0])


def test_opportunity_axes_share_one_cohort_and_preserve_zero_actions():
    f = cohorts([('A', 10000, 100, 30), ('B', 10000, 1000, 30)])
    extra = cohorts([('A', 10000, 1000000, 100)])
    extra['save_share_coin_per_1000'] = np.nan
    chart = opportunity(pd.concat([f, extra]))
    a = next(r for r in chart['data'] if r['分组'] == 'A')
    assert a['典型播放'] == 100 and a['视频数'] == 30
    f['save_share_coin_per_1000'] = 0
    chart = opportunity(f)
    assert '均为零' in chart['insight']['headline']
    assert chart['highlights'][1]['value'] == '全部为零'
    chart = profile(f, size_band(f), SIZE_LABELS, 'test', '规模')
    assert '基线为零' in chart['insight']['headline']
    assert all(r['行动相对样本'] is None for r in chart['data'])


def test_small_profile_cohorts_remain_visible_as_missing_performance():
    f = cohorts([('A', 1000, 100, 30), ('B', 100000, 1000, 5)])
    chart = profile(f, size_band(f), SIZE_LABELS, 'test', '规模')
    assert len(chart['data']) == 2
    assert chart['data'][1]['视频数'] == 5
    assert chart['data'][1]['播放相对样本'] is None
    assert chart['option']['series'][0]['data'][1]['value'] is None
    assert chart['option']['series'][1]['data'][1]['value'] is None


def test_comment_and_danmaku_volume_is_normalized_by_its_own_source(sample):
    sample.add(Comment(id='SOURCE_C', video_id='BVTEST000001', content='游戏攻略 游戏攻略'))
    sample.add_all([Danmaku(id=f'SOURCE_D{i}', video_id='BVTEST000001', content='游戏攻略', offset_seconds=10) for i in range(10)])
    sample.commit()
    result = analyze(sample, 'text')
    rows = result['tables']['分来源词频']
    for word in ['游戏', '攻略']:
        c = next(r for r in rows if r['词语'] == word and r['来源'] == '评论/回复')
        d = next(r for r in rows if r['词语'] == word and r['来源'] == '弹幕')
        assert c['频次'] == 2 and d['频次'] == 10
        assert c['每千条文本出现次数'] == 2000 and d['每千条文本出现次数'] == 1000
    assert len(result['charts']) == 2
    assert all(c.get('highlights') for c in result['charts'])
    scoped = analyze(sample, 'text', text_source='comments')
    assert len(scoped['charts']) == 1
    assert {r['来源'] for r in scoped['charts'][0]['data']} == {'评论/回复'}


def test_relationship_bins_keep_ties_and_small_cohorts_without_fake_trend(sample):
    r = analyze(sample, 'correlation')
    assert len(r['charts']) == 1
    c = r['charts'][0]
    assert len(c['option']['grid']) == 2
    assert sum(row['共同有效样本'] for row in c['data']) == r['test']['n']
    assert all(row['可比较Y典型表现'] is None for row in c['data'])
    assert all(point[1] is None for point in c['option']['series'][1]['data'])


@pytest.mark.parametrize('module', ['overview', 'descriptive', 'correlation', 'comparison', 'trends', 'engagement', 'text', 'quality'])
def test_visible_chart_budget_replaces_repeated_rankings(sample, module):
    assert len(analyze(sample, module)['charts']) <= 2

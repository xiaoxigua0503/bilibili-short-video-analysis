"""Frozen-data analysis, assignment minima, scopes and reusable NLP aggregates."""

import pytest

from backend.analytics.service import analyze
from backend.analytics.text_index import build_index, summary
from backend.database.models import Account, Comment, Danmaku, Video


def test_overview_is_an_analysis_summary_not_a_collection_dashboard(client,sample):
    data=client.get('/api/overview').json()
    assert 'collection' not in data and 'recent_jobs' not in data
    assert data['metrics']['median_views']==250
    assert data['metrics']['comment_videos']==0
    assert "requirements" not in data
    assert data["findings"] and data["title"] == "数据总览"


def test_account_correlation_uses_unique_accounts_not_video_rows(client,sample):
    row=sample.get(Account,900001)
    row.total_views=10000
    sample.commit()
    data=client.get('/api/analytics/correlation?scope=accounts&x=followers&y=total_views').json()
    assert data['test']['n']==1 and data['test']['coefficient'] is None
    assert data['test']['x']=='粉丝数'
    assert client.get('/api/analytics/correlation?scope=accounts&x=duration&y=views').status_code==422


def test_account_comparison_and_same_cohort_engagement(sample):
    grouped=analyze(sample,'comparison',group='creator')['tables']['分组对比']
    assert len(grouped)==1 and grouped[0]['videos']==4
    row=sample.get(Video,'BVTEST000001')
    row.coins=None
    sample.commit()
    result=analyze(sample,'engagement')
    contributions=result['tables']['互动构成']
    assert all(row['n']==3 for row in contributions)
    _,v=__import__('backend.analytics.service',fromlist=['load_frames']).load_frames(sample)
    assert sum(row['mean_rate'] for row in contributions)==pytest.approx(v.engagement_rate.mean())


def test_timeline_includes_zero_sample_months(sample):
    from datetime import datetime,timezone
    sample.get(Video,'BVTEST000001').published_at=datetime(2025,3,1,tzinfo=timezone.utc)
    sample.commit()
    rows=analyze(sample,'trends')['tables']['发布月份队列']
    feb=next(row for row in rows if row['month']=='2025-02')
    assert feb['videos']==0 and feb['creators']==0 and feb['median_views'] is None


def test_term_index_matches_raw_rows_and_respects_filters(sample,tmp_path):
    sample.add_all([
        Comment(id='TEST_C1',video_id='BVTEST000001',content='游戏攻略 游戏攻略 非常精彩'),
        Comment(id='TEST_C2',video_id='BVTEST000002',content='射击游戏 测试内容'),
        Danmaku(id='TEST_D1',video_id='BVTEST000001',content='游戏攻略',offset_seconds=10),
    ])
    sample.commit()
    path=tmp_path/'terms.sqlite3'
    build_index(sample,path)
    for sources in [['comments'],['danmaku'],['comments','danmaku']]:
        for ids in [['BVTEST000001'],['BVTEST000002'],['BVTEST000001','BVTEST000002']]:
            volumes,indexed,used=summary(sample,ids,sources,path)
            raw_volumes,raw,_=summary(sample,ids,sources,tmp_path/'absent.sqlite3')
            assert used and volumes==raw_volumes and indexed==raw
    sample.add(Comment(id='TEST_C3',video_id='BVTEST000001',content='新增测试语料'))
    sample.commit()
    volumes,_,used=summary(sample,['BVTEST000001'],['comments'],path)
    assert not used and volumes=={'comments':2}  # Stale derived data cannot masquerade as current.


def test_export_contains_actual_analysis_and_escaped_text(client,sample):
    sample.get(Video,'BVTEST000001').title='<script>alert(1)</script>'
    sample.commit()
    response=client.get('/api/analytics/engagement?export_format=html')
    assert response.status_code==200 and 'text/html' in response.headers['content-type']
    assert '互动构成' in response.text and 'echarts' in response.text
    assert '<script>alert(1)</script>' not in response.text
    assert 'analysis-engagement.html' in response.headers['content-disposition']
    quality=client.get('/api/analytics/quality').json()
    assert quality["quality"] == {"video_duplicates": 0, "account_duplicates": 0, "invalid_duration": 0}
    assert "requirements" not in quality
    assert not any('采集阶段' in name for name in quality['tables'])


@pytest.mark.parametrize("module", ["overview", "comparison", "quality"])
def test_web_analysis_contains_data_results_without_internal_label_audit(client, sample, module):
    row = sample.get(Video, "BVTEST000001")
    row.metadata_extra = {"game_classification": {"status": "inferred", "confidence": "low"}, "owner": {"mid": 900001}}
    sample.commit()
    url = "/api/overview" if module == "overview" else "/api/analytics/" + module
    response = client.get(url)
    assert response.status_code == 200
    for internal in ["置信度", "上下文推定", "game_confidence", "strict_views_n", '"requirements"']:
        assert internal not in response.text
    detail = client.get("/api/assets/records/videos/BVTEST000001").json()
    assert "game_classification" not in detail["metadata_extra"]
    assert detail["metadata_extra"]["owner"]["mid"] == 900001
    assert row.metadata_extra["game_classification"]["confidence"] == "low"

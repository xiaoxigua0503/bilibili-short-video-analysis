"""Visual evidence must agree with samples, thresholds and exported insights."""
import json
import pytest

from backend.analytics.service import analyze
from backend.database.models import Video
from backend.visualization.charts import concentration, bar
from backend.visualization.report import render_report


@pytest.mark.parametrize("module", ["overview", "descriptive", "correlation", "comparison", "trends", "engagement", "text", "quality"])
def test_every_analysis_visual_carries_local_evidence(sample, module):
    result = analyze(sample, module)
    for chart in result["charts"]:
        assert chart["insight"]["headline"]
        assert chart["data"]
        assert chart["insight"]["metrics"]
    json.dumps(result, allow_nan=False)


def test_concentration_handles_small_samples_ties_and_zero_total():
    chart = concentration([90, 5, 5, None, float('nan')])
    assert chart["data"][0]["头部视频数"] == 1
    assert chart["data"][0]["累计播放占比 %"] == 90
    assert '33.3%' in chart["insight"]["headline"]  # Never call 1/3 "top 10%".
    assert chart["insight"]["metrics"][-1]["value"] == '1'
    assert chart["data"][-1]["累计播放占比 %"] == 100
    assert concentration([0, 0]) is None
    assert concentration([]) is None
    tied = concentration([10] * 10)
    assert tied["insight"]["metrics"][-1]["value"] == '8'


def test_missing_metric_coverage_in_matrix_and_age_insights(sample):
    sample.get(Video, 'BVTEST000001').comments = None
    sample.commit()
    result = analyze(sample, 'correlation')
    pair = next(row for row in result['tables']['相关矩阵共同有效样本量'] if row['指标'] == '时长（秒）')
    assert pair['评论'] == 3
    assert result['test']['n'] == 3
    assert result['charts'][0]['insight']['metrics'][1]['value'] == '3'
    assert sum(r['共同有效样本'] for r in result['charts'][0]['data']) == 3


def test_chart_insights_and_data_export_beside_each_visual(sample):
    result = analyze(sample, 'descriptive')
    result['charts'][0]['insight']['headline'] = '<script>unsafe()</script>'
    html = render_report(result)
    assert html.count('<aside class="chart-insight">') == len(result['charts'])
    assert '<script>unsafe()</script>' not in html
    assert '&lt;script&gt;unsafe()&lt;/script&gt;' in html
    assert '计算说明' not in html and '口径与限制' not in html and '<h2>分析结果</h2>' not in html
    assert html.index('chart-container') < html.index('<aside class="chart-insight">')


def test_zero_and_missing_values_do_not_produce_fake_rank_or_percent():
    result = bar('零值', ['a', 'b'], [0, 0])
    assert '均为 0' in result['insight']['headline']
    assert not result['insight']['observations']
    missing = bar('缺失', ['a', 'b'], [None, float('nan')])
    assert '没有达到展示门槛' in missing['insight']['headline']


def test_small_monthly_cohorts_stay_in_data_but_do_not_suggest_performance_trends(sample):
    result = analyze(sample, 'trends')
    rows = result['tables']['发布月份队列']
    assert rows[0]['median_views'] == 250 and rows[0]['views_n'] == 4
    chart = next(c for c in result['charts'] if c['title'] == '发布队列复盘：表现变化还是样本变了？')
    assert chart['data'][0]['播放中位数'] is None or __import__('pandas').isna(chart['data'][0]['播放中位数'])
    assert chart['data'][0]['播放有效n'] == 4
    assert chart['insight']['metrics'][0]['value'] == '0'

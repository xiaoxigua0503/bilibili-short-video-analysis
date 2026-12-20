"""Evidence classification and distribution semantics, isolated from live research data."""

import pytest

from backend.analytics.games import classify_game
from backend.analytics.service import analyze
from backend.database.models import Video
from backend.utils.classify_games import reclassify


@pytest.mark.parametrize(
    "title,tags,expected",
    [
        ("【CS:GO】道具教学", [], "CSGO"),
        ("【崩坏：星穹铁道】剧情", [], "崩坏星穹铁道"),
        ("集锦", ["第五⼈格"], "第五人格"),
        ("集锦", ["VALORANT"], "无畏契约"),
        ("【幻塔】更新", [], "幻塔"),
        ("【明日方舟：终末地】PV", [], "明日方舟终末地"),
        ("我的世界宝可梦整合包", ["宝可梦"], "我的世界"),
        ("绝区零联动PV", ["原神UP主激励计划", "GameTips原神"], "绝区零"),
        ("集锦", ["发现《原神》"], None),
        ("生活记录", ["原神UP主激励计划"], None),
        ("集锦", ["CODMC", "unicorncsgo"], None),
        ("原神 VS 我的世界", [], None),
    ],
)
def test_evidence_rules(title, tags, expected):
    assert classify_game(title, tags)["game"] == expected


def test_multiple_status_and_candidates():
    result = classify_game("原神与鸣潮对比")
    assert result["status"] == "multiple"
    assert result["candidates"] == ["原神", "鸣潮"]


def test_backfill_is_dry_by_default_and_preserves_source_metadata(sample):
    row = sample.get(Video, "BVTEST000001")
    row.title = "【CS:GO】教学"
    row.metadata_extra = {"owner": {"mid": 900001}, "ranking": {"eligible_rank": 1}}
    sample.commit()
    assert reclassify(sample)["changed"] == 4
    assert row.game == "TEST_GAME"
    reclassify(sample, apply=True)
    assert row.game == "CSGO"
    assert row.metadata_extra["owner"]["mid"] == 900001
    assert row.metadata_extra["game_classification"]["original_game"] == "TEST_GAME"
    assert reclassify(sample, apply=True)["changed"] == 0
    assert row.metadata_extra["game_classification"]["original_game"] == "TEST_GAME"


def test_unknown_games_do_not_compete_as_a_game_and_small_groups_are_visible(sample):
    sample.get(Video, "BVTEST000001").game = None
    sample.commit()
    result = analyze(sample, "comparison")
    assert len(result["tables"]["分组对比"]) == 1
    assert result["tables"]["分组对比"][0]["videos"] == 3
    assert not result["tables"]["分组对比"][0]["comparison_eligible"]
    assert not result["charts"]


def test_boxplot_transformation_and_coverage(sample):
    from backend.visualization.charts import distribution
    box = distribution("长尾", {"样本": [100, 200, 300, 400]}, logarithmic=True)
    values = box["option"]["series"][0]["data"][0]
    assert values[2] == pytest.approx(__import__("math").log10(251))
    assert "category" in [
        r["field"] for r in analyze(sample, "quality")["tables"]["视频字段缺失"]
    ]


def test_normalized_danmaku_compares_progress_with_fixed_video_denominator(sample):
    from backend.database.models import Danmaku

    sample.add_all(
        [
            Danmaku(
                id="TEST_PROGRESS1",
                video_id="BVTEST000001",
                content="测试",
                offset_seconds=30,
            ),
            Danmaku(
                id="TEST_PROGRESS2",
                video_id="BVTEST000002",
                content="测试",
                offset_seconds=60,
            ),
            Danmaku(
                id="TEST_PROGRESS3",
                video_id="BVTEST000002",
                content="测试",
                offset_seconds=120,
            ),
            Danmaku(
                id="TEST_PROGRESS4",
                video_id="BVTEST000002",
                content="测试",
                offset_seconds=121,
            ),
        ]
    )
    sample.commit()
    rows = analyze(sample, "text")["tables"]["弹幕标准化播放位置"]
    assert len(rows) == 10
    assert rows[5]["danmaku"] == 2 and rows[5]["mean_per_video"] == 1
    assert rows[9]["danmaku"] == 1  # Exactly at duration belongs to the final bin.
    assert rows[0]["danmaku"] == 0
    assert all(row["videos"] == 2 for row in rows)
    assert sum(row["danmaku"] for row in rows) == 3


def test_eligible_game_charts_use_same_groups_and_report_valid_rate_counts(sample):
    from backend.database.models import Account

    sample.add_all(
        [
            Account(id=900002, name="TEST_TWO", source="test"),
            Account(id=900003, name="TEST_THREE", source="test"),
        ]
    )
    sample.flush()
    for i in range(5, 11):
        sample.add(
            Video(
                id=f"BVTEST{i:06d}",
                creator_id=900001 + i % 3,
                title="TEST",
                game="TEST_GAME",
                duration=60,
                views=100,
                likes=2,
                source="test",
                gaming_evidence="test",
                url="https://www.bilibili.com/",
            )
        )
    sample.commit()
    data = analyze(sample, "comparison")
    assert len(data["charts"]) == 1  # Reach-only fallback; joint action cohort is too small.
    assert not any(c["title"] == "各组互动率中位数" for c in data["charts"])
    row = data["tables"]["分组对比"][0]
    assert row["comparison_eligible"] and row["videos"] == 10 and row["creators"] == 3
    assert row["engagement_n"] == 4
    rates = data["tables"]["分组互动有效样本"]
    assert next(r for r in rates if r["metric"] == "点赞")["n"] == 10
    assert next(r for r in rates if r["metric"] == "投币")["n"] == 4
    json_data = __import__("json").dumps(data, allow_nan=False)
    assert json_data


@pytest.mark.parametrize(
    "title,tags,game,status",
    [
        ("来自少年游的瓜", ["天龙八部", "新天龙八部端"], "新天龙八部", "identified"),
        ("晴空现蔚蓝up编造虚假攻略", ["黎明觉醒"], "黎明觉醒", "identified"),
        ("空洞骑士log的2023LPL应援视频", ["电子竞技", "LPL"], "英雄联盟", "identified"),
        (
            "【BYD塞尔达传说】最新视频来袭，快来看看吧！",
            ["植物大战僵尸"],
            "植物大战僵尸",
            "identified",
        ),
        ("明日方舟与终末地对比", [], None, "multiple"),
        ("DOTA2x怪物猎人联动", [], None, "multiple"),
        ("集锦", ["CSGO", "CS2"], None, "ambiguous"),
        ("屏障生存！抓住宝可梦", ["我的世界", "宝可梦"], None, "ambiguous"),
        (
            "方块宝可梦整合包发布",
            ["我的世界", "Cobblemon", "宝可梦"],
            "我的世界",
            "identified",
        ),
        ("好评率仅7%的游戏，三国杀劲敌", ["三国杀", "战争雷霆"], None, "ambiguous"),
        ("【小小英雄快递员】预告", [], "小小英雄快递员", "identified"),
    ],
)
def test_context_and_conflicting_evidence(title, tags, game, status):
    result = classify_game(title, tags)
    assert (result["game"], result["status"]) == (game, status)


def test_review_report_keeps_prior_audit_and_updates_queue(sample, tmp_path):
    import csv
    import io
    import json

    from backend.utils.classify_games import review_csv, save_report

    first = reclassify(sample, apply=True)
    sample.commit()
    save_report(first, tmp_path)
    second = reclassify(sample, apply=True)
    sample.commit()
    save_report(second, tmp_path)
    history = list(
        (tmp_path / "data/processed/game-classification-history").glob("*.json")
    )
    assert len(history) == 1
    assert json.loads(history[0].read_text())["generated_at"] == first["generated_at"]
    queue = list(csv.DictReader(io.StringIO(review_csv(second))))
    assert len(queue) == second["after_missing"] == 4
    assert all(row["original_game"] == "TEST_GAME" for row in queue)


def test_duration_groups_stay_in_chronological_order(sample):
    result = analyze(sample, "comparison", group="duration_group")
    assert [row["duration_group"] for row in result["tables"]["分组对比"]] == [
        "1–3分钟",
        "3–5分钟",
    ]


def test_metric_sample_counts_and_heatmap_tooltip_do_not_overstate_coverage(sample):
    from backend.database.models import Account

    sample.add_all(
        [
            Account(id=900002, name="TWO", source="test"),
            Account(id=900003, name="THREE", source="test"),
        ]
    )
    sample.flush()
    for i in range(5, 12):
        sample.add(
            Video(
                id=f"BVTEST{i:06d}",
                creator_id=900001 + i % 3,
                title="TEST",
                game="TEST_GAME",
                duration=60,
                views=None if i == 11 else 100,
                likes=2,
                source="test",
                gaming_evidence="test",
                url="https://www.bilibili.com/",
            )
        )
    sample.commit()
    data = analyze(sample, "comparison")
    rows = data["tables"]["分组对比"]
    assert rows[0]["videos"] == 11 and rows[0]["views_n"] == 10
    assert rows[0]["views_creators"] == 3
    median_chart = next(c for c in data["charts"] if c["title"] == "各组播放中位数")
    assert "播放n=10" in median_chart["option"]["yAxis"][0]["data"][0]
    assert len(data['charts']) == 1  # No joint cohort: never impute missing events.
    rates = data['tables']['分组互动有效样本']
    assert next(r for r in rates if r['metric'] == '点赞')['n'] == 10
    assert next(r for r in rates if r['metric'] == '投币')['n'] == 4
    assert '行动指标还不足' in median_chart['insight']['headline']


def test_missing_views_cannot_make_group_eligible(sample):
    from backend.database.models import Account

    sample.add_all(
        [
            Account(id=900002, name="TWO", source="test"),
            Account(id=900003, name="THREE", source="test"),
        ]
    )
    sample.flush()
    for i in range(5, 12):
        sample.add(
            Video(
                id=f"BVTEST{i:06d}",
                creator_id=900001 + i % 3,
                title="TEST",
                game="TEST_GAME",
                duration=60,
                views=None,
                source="test",
                gaming_evidence="test",
                url="https://www.bilibili.com/",
            )
        )
    sample.commit()
    data = analyze(sample, "comparison")
    row = data["tables"]["分组对比"][0]
    assert row["videos"] == 11 and row["views_n"] == 4
    assert row["views_creators"] == 1 and not row["comparison_eligible"]
    assert not data["charts"]


def test_tall_charts_keep_legend_above_plot_and_bound_long_labels():
    from backend.visualization.charts import group_bar

    chart = group_bar("测试", ["很长的账号名字与样本量说明" * 3] * 20, list(range(20)))
    assert chart["option"]["legend"][0]["top"] == 55
    assert chart["option"]["grid"]["top"] == 100
    assert chart["option"]["yAxis"][0]["axisLabel"]["overflow"] == "truncate"
    assert chart["option"]["xAxis"][0]["axisLabel"]["hideOverlap"]

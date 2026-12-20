from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from backend.analytics.game_context import fingerprint, resolve_context
from backend.analytics.games import classify_game
from backend.analytics.service import analyze
from backend.database.models import Video
from backend.utils.classify_games import contextual_csv, reclassify


def video(title="集锦", tags=None, description="", published_at=None):
    return SimpleNamespace(
        id="CONTEXT_TEST",
        title=title,
        tags=tags or [],
        description=description,
        creator_id=1,
        published_at=published_at,
    )


def test_context_edition_uses_video_date_not_channel_majority():
    v = video(tags=["CSGO", "CS2"], published_at=datetime(2025, 1, 1, tzinfo=UTC))
    result = resolve_context(v, classify_game(v.title, v.tags), None, {"CSGO": 9})
    assert result["game"] == "CS2"
    assert result["status"] == "inferred"
    assert result["confidence"] == "medium"
    assert result["candidates"] == ["CS2", "CSGO"]


def test_creator_prior_remains_low_confidence_and_does_not_claim_confirmation():
    v = video()
    result = resolve_context(v, classify_game(v.title, v.tags), None, {"原神": 8})
    assert result["game"] == "原神"
    assert result["confidence"] == "low"
    assert result["strict_status"] == "insufficient"


def test_explicit_description_overrides_unrelated_channel_name():
    v = video(description="游戏名：深岩银河")
    account = SimpleNamespace(name="怪物猎人旅人", description="", tags=[])
    result = resolve_context(v, classify_game(v.title, v.tags), account, {})
    assert result["game"] == "深岩银河"
    assert any(e["source"] == "description" for e in result["evidence"])


def test_review_rejects_changed_input():
    v = video()
    review = {
        "input_fingerprint": fingerprint(v),
        "game": "原神",
        "confidence": "low",
        "reason": "history",
    }
    v.description = "different content"
    with pytest.raises(ValueError, match="Stale"):
        resolve_context(v, classify_game(v.title, v.tags), None, {}, review=review)


def test_edition_date_and_thumbnail_changes_invalidate_review():
    v = video(published_at=datetime(2025, 1, 1, tzinfo=UTC))
    before = fingerprint(v)
    v.published_at = datetime(2021, 1, 1, tzinfo=UTC)
    assert fingerprint(v) != before
    before = fingerprint(v)
    v.thumbnail = "https://example.test/revised-cover.jpg"
    assert fingerprint(v) != before


def test_context_reclassification_is_repeatable_and_preserved_by_default(sample):
    row = sample.get(Video, "BVTEST000001")
    row.title, row.tags = "集锦", []
    row.description = "游戏名：深岩银河"
    sample.commit()
    report = reclassify(sample, apply=True, context=True)
    assert row.game == "深岩银河"
    assert row.metadata_extra["game_classification"]["original_game"] == "TEST_GAME"
    assert reclassify(sample)["changed"] == 0
    assert reclassify(sample, context=True)["changed"] == 0
    assert "深岩银河" in contextual_csv(report)


def test_scope_categories_do_not_compete_and_internal_labels_are_not_shown(sample):
    rows = sample.query(Video).order_by(Video.id).all()
    for row, game, status in zip(
        rows,
        ["多游戏综合", "游戏行业与工具", "原神", "原神"],
        ["multi_game", "non_game", "inferred", "identified"],
    ):
        row.game = game
        row.metadata_extra = {
            "game_classification": {
                "status": status,
                "confidence": "low" if status == "inferred" else "high",
            }
        }
    sample.commit()
    all_rows = analyze(sample, "comparison")["tables"]["分组对比"]
    assert len(all_rows) == 1
    assert all_rows[0]["videos"] == 2
    assert "inferred_videos" not in all_rows[0]
    assert "low_confidence_videos" not in all_rows[0]
    assert "strict_views_n" not in all_rows[0]

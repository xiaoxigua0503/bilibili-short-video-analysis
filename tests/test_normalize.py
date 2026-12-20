from types import SimpleNamespace
from backend.crawler.normalize import (
    duration,
    normalize_detail,
    integer,
    timestamp,
)
import pytest


@pytest.mark.parametrize(
    "value,expected",
    [
        ("09:59", 599),
        ("10:00", 600),
        ("1:00:01", 3601),
        (None, None),
        ("1:99", None),
        ("1:x", None),
        (30, 30),
    ],
)
def test_duration(value, expected):
    assert duration(value) == expected


def test_detail_camel_case_account_fields():
    state = {
        "videoData": {
            "bvid": "BV1234567890",
            "duration": 120,
            "owner": {"mid": 123, "name": "name"},
            "stat": {"view": 0},
        },
        "upData": {
            "fans": 12,
            "level_info": {"current_level": 6},
            "Official": {"title": "认证"},
            "regtime": 0,
            "archiveCount": 7,
        },
    }
    existing = SimpleNamespace(
        id="BV1234567890",
        creator_id=123,
        title="test",
        url="test",
        gaming_evidence="tid=17",
    )
    a, v = normalize_detail(state, existing)
    assert a["followers"] == 12 and a["level"] == 6 and a["video_count"] == 7
    assert a["created_at"] is None and a["verification"] == "认证"
    assert v["views"] == 0 and v["shares"] is None


def test_safe_integer_and_timestamp():
    assert integer(-1) is None and integer(True) is None
    assert timestamp(10**40) is None


@pytest.mark.parametrize("seconds", [0, 600, None])
def test_detail_rejects_ineligible_duration(seconds):
    from backend.crawler.normalize import ValidationFailure

    existing = SimpleNamespace(id="BV1234567890", creator_id=123)
    with pytest.raises(ValidationFailure):
        normalize_detail(
            {"videoData": {"bvid": existing.id, "duration": seconds}}, existing
        )

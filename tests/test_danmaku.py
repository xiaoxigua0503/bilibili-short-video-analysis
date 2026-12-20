import pytest
from backend.crawler.danmaku import decode_segment


def encoded_varint(value):
    data = bytearray()
    while value >= 128:
        data.append((value & 127) | 128)
        value >>= 7
    data.append(value)
    return bytes(data)


def proto_field(number, value):
    if isinstance(value, int):
        return encoded_varint(number << 3) + encoded_varint(value)
    if isinstance(value, str):
        value = value.encode()
    return encoded_varint((number << 3) | 2) + encoded_varint(len(value)) + value


def test_public_danmaku_wire_fields_and_unknown_fields():
    elem = b"".join(
        [
            proto_field(1, 123456),
            proto_field(2, 1250),
            proto_field(7, "TEST_ONLY 游戏弹幕"),
            proto_field(8, 1700000000),
            proto_field(6, "private_hash_not_saved"),
            proto_field(31, 3),
        ]
    )
    result = decode_segment(proto_field(1, elem))
    assert len(result) == 1 and result[0]["id"] == "123456"
    assert result[0]["content"] == "TEST_ONLY 游戏弹幕" and result[0]["offset_seconds"] == 1.25
    assert "private_hash_not_saved" not in str(result)


def test_zero_offset_and_string_identifier():
    elem = proto_field(12, "1234567890123456789") + proto_field(7, "TEST_ONLY 零秒")
    result = decode_segment(proto_field(1, elem))
    assert result[0]["offset_seconds"] == 0 and result[0]["id"] == "1234567890123456789"


@pytest.mark.parametrize("payload", [b"\x0a\x05x", b"\x80", b"\x00", b"\xff" * 12])
def test_truncated_or_invalid_wire_is_rejected(payload):
    with pytest.raises(ValueError):
        decode_segment(payload)


def test_public_style_fields_are_preserved_without_user_hash():
    elem = b"".join(
        [
            proto_field(1, 123),
            proto_field(2, 3000),
            proto_field(3, 1),
            proto_field(4, 25),
            proto_field(5, 16777215),
            proto_field(6, "PRIVATE_DO_NOT_SAVE"),
            proto_field(7, "TEST_ONLY"),
            proto_field(9, 5),
            proto_field(11, 0),
            proto_field(13, 0),
        ]
    )
    row = decode_segment(proto_field(1, elem))[0]
    assert row["metadata_extra"] == dict(
        mode=1, font_size=25, color=16777215, weight=5, pool=0, attr=0
    )
    assert "PRIVATE_DO_NOT_SAVE" not in str(row)

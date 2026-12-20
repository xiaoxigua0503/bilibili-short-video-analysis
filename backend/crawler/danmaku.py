"""Decode only public DanmakuElem fields from normal player protobuf responses.

No signatures or requests are generated here. Unknown protobuf fields are skipped;
commenter identifiers and hashes are deliberately not retained.
"""

from backend.crawler.normalize import timestamp


def varint(payload, position):
    value = 0
    for shift in range(0, 70, 7):
        if position >= len(payload):
            raise ValueError("弹幕 protobuf 被截断")
        byte = payload[position]
        position += 1
        if shift == 63 and byte > 1:
            raise ValueError("弹幕 protobuf 整数溢出")
        value |= (byte & 127) << shift
        if not byte & 128:
            return value, position
    raise ValueError("弹幕 protobuf 整数过长")


def fields(payload):
    position = 0
    while position < len(payload):
        key, position = varint(payload, position)
        number, wire = key >> 3, key & 7
        if not number:
            raise ValueError("无效的 protobuf 字段")
        if wire == 0:
            value, position = varint(payload, position)
        elif wire == 2:
            size, position = varint(payload, position)
            if size > len(payload) - position:
                raise ValueError("弹幕 protobuf 长度异常")
            value = payload[position : position + size]
            position += size
        elif wire in (1, 5):
            size = 8 if wire == 1 else 4
            if size > len(payload) - position:
                raise ValueError("弹幕 protobuf 固定字段被截断")
            value = payload[position : position + size]
            position += size
        else:
            raise ValueError("不支持的弹幕 protobuf 字段类型")
        yield number, wire, value


def decode_segment(payload):
    records = []
    for number, wire, message in fields(payload):
        if number != 1 or wire != 2:
            continue
        elem = {}
        for tag, kind, value in fields(message):
            if (kind == 0 and tag in (1, 2, 3, 4, 5, 8, 9, 11, 13)) or (
                kind == 2 and tag in (7, 10, 12)
            ):
                elem[tag] = value
        content = elem.get(7, b"").decode("utf-8")
        identifier = elem.get(12, b"").decode("utf-8") or str(elem.get(1) or "")
        progress = elem.get(2, 0)
        if not identifier or not content.strip() or progress is None or not 0 <= progress < 600000:
            continue
        records.append(
            {
                "id": identifier,
                "content": content,
                "offset_seconds": progress / 1000,
                "published_at": timestamp(elem.get(8)),
                "metadata_extra": {
                    **{
                        name: elem[tag]
                        for tag, name in {
                            3: "mode",
                            4: "font_size",
                            5: "color",
                            9: "weight",
                            11: "pool",
                            13: "attr",
                        }.items()
                        if tag in elem
                    },
                    **({"action": elem[10].decode("utf-8")} if 10 in elem else {}),
                },
            }
        )
    return records

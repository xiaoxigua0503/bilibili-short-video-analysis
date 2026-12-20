import base64
import json

from sqlalchemy import func, literal
from sqlalchemy.dialects.postgresql import JSONB, insert

from backend.database.models import Account, Video, utcnow


def _nul_display(value):
    if isinstance(value, str):
        return value.replace("\x00", "␀")
    if isinstance(value, list):
        return [_nul_display(item) for item in value]
    if isinstance(value, dict):
        return {_nul_display(key): _nul_display(item) for key, item in value.items()}
    return value


def text_storage_record(model, record):
    """PostgreSQL cannot store NUL in text or JSONB. Preserve the original bytes,
    and use the visible Unicode control picture only in the display representation.
    Ordinary records are unchanged; this never changes identifiers or missing values.
    """
    if model.__tablename__ not in ("comments", "danmaku"):
        return record
    content = record.get("content")
    metadata = record.get("metadata_extra")
    display_content = _nul_display(content)
    display_metadata = _nul_display(metadata)
    originals = {}
    if display_content != content:
        originals["content"] = base64.b64encode(content.encode("utf-8")).decode("ascii")
    if display_metadata != metadata:
        originals["metadata_extra"] = base64.b64encode(
            json.dumps(metadata, ensure_ascii=True).encode("utf-8")
        ).decode("ascii")
    if not originals:
        return record
    result = dict(record)
    if display_content != content:
        result["content"] = display_content
    result["metadata_extra"] = {
        **(display_metadata or {}),
        "_gamescope_storage": {
            "codec": "nul-control-picture-v1",
            "original_utf8_base64": originals,
        },
    }
    return result


def database_error_summary(error):
    """Keep useful diagnostics without SQL statements, parameter values or credentials."""
    original = getattr(error, "orig", error)
    sqlstate = getattr(original, "sqlstate", None)
    hint = {
        "22001": "字段长度超出数据库定义",
        "22003": "数字超出数据库字段范围",
        "22021": "文本编码无效",
        "22P05": "数据库不支持的 Unicode 字符",
    }.get(sqlstate, "数据库拒绝该记录；已保留成功断点")
    if "cannot contain NUL" in str(original):
        hint = "文本包含 PostgreSQL 不支持的 NUL (0x00)"
    return f"{type(error).__name__} / {type(original).__name__} / SQLSTATE={sqlstate or 'client'}：{hint}"


def upsert(session, model, records):
    """Do not erase known values when an endpoint omits a field. Caller owns transaction."""
    if not records:
        return
    # Different endpoints expose different columns. Insert rows separately to preserve defaults.
    for record in records:
        record = text_storage_record(model, record)
        if hasattr(model, "collected_at"):
            record = {**record, "collected_at": utcnow()}
        stmt = insert(model).values(**record)
        updates = {
            k: func.coalesce(getattr(stmt.excluded, k), getattr(model, k))
            for k in record
            if k != "id"
        }
        if (record.get("metadata_extra") or {}).get("_gamescope_storage"):
            updates["metadata_extra"] = func.coalesce(
                model.metadata_extra, literal({}, type_=JSONB)
            ).op("||")(stmt.excluded.metadata_extra)
        session.execute(stmt.on_conflict_do_update(index_elements=["id"], set_=updates))


def counts(session):
    return {
        "accounts": session.query(func.count(Account.id)).scalar(),
        "videos": session.query(func.count(Video.id)).scalar(),
    }

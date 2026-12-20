"""Relational text assets: bounded SQL pages and streaming filtered exports."""

import csv
import io
from datetime import date, datetime, time, timedelta, timezone
from typing import Literal

import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from backend.api.routes import category_condition, csv_safe, serialize
from backend.config import COMMENT_LIMIT
from backend.database.models import Account, Comment, Danmaku, Video
from backend.database.session import get_db
from backend.visualization.charts import line

router = APIRouter(prefix="/api/assets")
Kind = Literal["comments", "danmaku"]


class TextFilters:
    def __init__(
        self,
        q: str = Query("", max_length=100),
        creator_id: int | None = Query(None, ge=1),
        video_id: str = Query("", max_length=20),
        game: str = Query("", max_length=100),
        category: str = Query("", max_length=100),
        start: date | None = None,
        end: date | None = None,
        min_likes: int | None = Query(None, ge=0),
        max_likes: int | None = Query(None, ge=0),
        comment_type: Literal["all", "top", "reply"] = "all",
        min_offset: float | None = Query(None, ge=0),
        max_offset: float | None = Query(None, ge=0),
    ):
        if (
            start
            and end
            and start > end
            or min_likes is not None
            and max_likes is not None
            and min_likes > max_likes
            or min_offset is not None
            and max_offset is not None
            and min_offset > max_offset
        ):
            raise HTTPException(422, "筛选范围的下限不能大于上限")
        self.values = locals().copy()

    def conditions(self, model):
        v = self.values
        conditions = []
        if v["q"]:
            escaped = (
                v["q"].replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            )
            conditions.append(model.content.ilike("%" + escaped + "%", escape="\\"))
        for key, col in [
            ("creator_id", Video.creator_id),
            ("video_id", model.video_id),
            ("game", Video.game),
            ("category", Video.category),
        ]:
            if v[key]:
                conditions.append(
                    category_condition(v[key])
                    if key == "category"
                    else col.is_(None)
                    if v[key] == "__missing__" and key == "game"
                    else col == v[key]
                )
        tz = timezone(timedelta(hours=8))
        if v["start"]:
            conditions.append(
                model.published_at >= datetime.combine(v["start"], time.min, tzinfo=tz)
            )
        if v["end"]:
            conditions.append(
                model.published_at <= datetime.combine(v["end"], time.max, tzinfo=tz)
            )
        if model is Comment:
            if v["min_likes"] is not None:
                conditions.append(Comment.likes >= v["min_likes"])
            if v["max_likes"] is not None:
                conditions.append(Comment.likes <= v["max_likes"])
            if v["comment_type"] != "all":
                conditions.append(
                    Comment.parent_id.is_(None)
                    if v["comment_type"] == "top"
                    else Comment.parent_id.is_not(None)
                )
        else:
            if v["min_offset"] is not None:
                conditions.append(Danmaku.offset_seconds >= v["min_offset"])
            if v["max_offset"] is not None:
                conditions.append(Danmaku.offset_seconds <= v["max_offset"])
        return conditions

    def query(self, model):
        return (
            select(model)
            .join(Video, Video.id == model.video_id)
            .where(*self.conditions(model))
        )


def model_for(kind):
    return Comment if kind == "comments" else Danmaku


def joined_rows(db, query, model):
    result = []
    for row, title, creator, name in db.execute(
        query.add_columns(Video.title, Video.creator_id, Account.name).join(
            Account, Account.id == Video.creator_id
        )
    ):
        item = serialize(row)
        item.update(video_title=title, creator_id=str(creator), creator_name=name)
        if model is Comment:
            item["comment_type"] = "回复" if row.parent_id else "顶层评论"
        else:
            extra = row.metadata_extra or {}
            item.update(
                {
                    key: extra.get(key)
                    for key in [
                        "cid",
                        "mode",
                        "color",
                        "fontsize",
                        "font_size",
                        "pool",
                        "weight",
                        "part",
                        "part_offset_seconds",
                    ]
                }
            )
        result.append(item)
    return result


@router.get("/{kind}/stats")
def text_stats(
    kind: Kind, filters: TextFilters = Depends(), db: Session = Depends(get_db)
):
    model = model_for(kind)
    q = filters.query(model).subquery()
    total, covered = db.execute(
        select(func.count(), func.count(func.distinct(q.c.video_id))).select_from(q)
    ).one()
    stats = {
        "total": total,
        "covered_videos": covered,
        "average_per_covered_video": float(np.divide(total, covered))
        if covered
        else None,
    }
    if model is Comment:
        replies = db.scalar(
            select(func.count()).select_from(q).where(q.c.parent_id.is_not(None))
        )
        stats.update(top_level=total - replies, replies=replies, comment_limit=COMMENT_LIMIT)
    # Platform totals refer to videos matching the channel/game/video scope, not text publication/keyword filters.
    v = filters.values
    scope = select(Video)
    for key, col in [
        ("creator_id", Video.creator_id),
        ("video_id", Video.id),
        ("game", Video.game),
        ("category", Video.category),
    ]:
        if v[key]:
            scope = scope.where(
                category_condition(v[key])
                if key == "category"
                else col.is_(None)
                if v[key] == "__missing__" and key == "game"
                else col == v[key]
            )
    scope = scope.subquery()
    aggregate = scope.c.comments if model is Comment else scope.c.danmaku
    reported, known, videos = db.execute(
        select(func.sum(aggregate), func.count(aggregate), func.count()).select_from(
            scope
        )
    ).one()
    stats.update(
        platform_reported=reported,
        platform_known_videos=known,
        scope_videos=videos,
        platform_scope_note="平台累计值按频道、视频、游戏及分区范围统计；不应用文本内容、日期或类型条件。",
    )
    return stats


@router.get("/danmaku/timeline")
def timeline(filters: TextFilters = Depends(), db: Session = Depends(get_db)):
    # Aggregate in PostgreSQL; only numeric bins enter Pandas, never millions of text records.
    bucket = func.floor(Danmaku.offset_seconds / 10) * 10
    rows = db.execute(
        select(bucket.label("seconds"), func.count().label("count"))
        .select_from(Danmaku)
        .join(Video, Video.id == Danmaku.video_id)
        .where(*filters.conditions(Danmaku))
        .group_by(bucket)
        .order_by(bucket)
    ).all()
    frame = pd.DataFrame(rows, columns=["seconds", "count"])
    if frame.empty:
        return {"chart": None, "total": 0}
    frame["count"] = pd.to_numeric(frame["count"])
    return {
        "chart": line(
            "已采集弹幕播放时间分布",
            frame.seconds.astype(int).astype(str).tolist(),
            {"弹幕条数": frame["count"].astype(int).tolist()},
            "10秒分箱；多视频按相对播放位置对齐，包含各分P累计位置",
        ),
        "total": int(frame["count"].sum()),
    }


@router.get("/{kind}/export")
def export_text(
    kind: Kind, filters: TextFilters = Depends(), db: Session = Depends(get_db)
):
    model = model_for(kind)

    def generate():
        stream = io.StringIO()
        writer = csv.writer(stream)
        keys = [c.name for c in model.__table__.columns]
        yield "\ufeff"
        writer.writerow(keys + ["video_title", "creator_id", "creator_name"])
        yield stream.getvalue()
        stream.seek(0)
        stream.truncate(0)
        query = (
            filters.query(model)
            .add_columns(Video.title, Video.creator_id, Account.name)
            .join(Account, Account.id == Video.creator_id)
            .order_by(model.id)
            .execution_options(yield_per=500)
        )
        for row, title, creator, name in db.execute(query):
            writer.writerow(
                [csv_safe(getattr(row, key)) for key in keys]
                + [csv_safe(title), str(creator), csv_safe(name)]
            )
            yield stream.getvalue()
            stream.seek(0)
            stream.truncate(0)

    return StreamingResponse(
        generate(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="gamescope-{kind}.csv"'},
    )


@router.get("/{kind}")
def text_list(
    kind: Kind,
    filters: TextFilters = Depends(),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    sort: Literal[
        "published_at", "collected_at", "likes", "reply_count", "offset_seconds", "id"
    ] = "collected_at",
    direction: Literal["asc", "desc"] = "desc",
    db: Session = Depends(get_db),
):
    model = model_for(kind)
    if not hasattr(model, sort):
        raise HTTPException(422, "该数据集不支持此排序字段")
    query = filters.query(model)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    col = getattr(model, sort)
    query = (
        query.order_by(
            (col.asc() if direction == "asc" else col.desc()).nullslast(), model.id
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return {
        "items": joined_rows(db, query, model),
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/{kind}/{record_id}")
def text_detail(kind: Kind, record_id: str, db: Session = Depends(get_db)):
    model = model_for(kind)
    rows = joined_rows(
        db,
        select(model)
        .join(Video, Video.id == model.video_id)
        .where(model.id == record_id),
        model,
    )
    if not rows:
        raise HTTPException(404, "记录不存在")
    item = rows[0]
    if model is Comment:
        root = item["root_id"] or item["id"]
        query = (
            select(Comment)
            .join(Video, Video.id == Comment.video_id)
            .where(
                Comment.video_id == item["video_id"],
                or_(Comment.id == root, Comment.root_id == root),
            )
            .order_by(Comment.published_at.asc().nullslast(), Comment.id)
            .limit(101)
        )
        item["thread"] = joined_rows(db, query, Comment)[:100]
        item["thread_note"] = (
            f"仅显示已采集的线程记录；每视频最多{COMMENT_LIMIT}条（含回复），父评论可能未进入样本。"
        )
    return item


@router.get("/records/{kind}/{record_id}")
def record_detail(
    kind: Literal["accounts", "videos"], record_id: str, db: Session = Depends(get_db)
):
    model = Account if kind == "accounts" else Video
    if kind == "accounts" and not record_id.isdecimal():
        raise HTTPException(422, "MID 必须为数字")
    row = db.get(model, int(record_id) if kind == "accounts" else record_id)
    if not row:
        raise HTTPException(404, "记录不存在")
    result = serialize(row)
    if model is Video:
        account = db.get(Account, row.creator_id)
        result["creator_name"] = account.name if account else None
        result["account"] = serialize(account) if account else None
        scope = Video.id == row.id
    else:
        scope = Video.creator_id == row.id
    result["collected_videos"] = db.scalar(
        select(func.count()).select_from(Video).where(scope)
    )
    for name, text_model in [
        ("collected_comments", Comment),
        ("collected_danmaku", Danmaku),
    ]:
        result[name] = db.scalar(
            select(func.count())
            .select_from(text_model)
            .join(Video, Video.id == text_model.video_id)
            .where(scope)
        )
    return result

import csv
import io
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import HTMLResponse, StreamingResponse
from sqlalchemy import String, func, or_, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.analytics.service import ACCOUNT_METRICS, METRICS, analyze, load_frames
from backend.database.models import Account, Video, utcnow
from backend.database.session import get_db
from backend.utils.cache import read_cached

router = APIRouter(prefix="/api")


def public_metadata(value):
    if not isinstance(value, dict):
        return value
    return {
        key: item
        for key, item in value.items()
        if key
        not in {
            "game_classification",
            "ranking",
            "discovery_keyword",
            "_gamescope_storage",
        }
    }


def serialize(row):
    return {
        c.name: (
            str(getattr(row, c.name))
            if c.name in ("id", "aid", "cid", "creator_id")
            and getattr(row, c.name) is not None
            else public_metadata(getattr(row, c.name))
            if c.name == "metadata_extra"
            else getattr(row, c.name)
        )
        for c in row.__table__.columns
        if c.name not in {"qualification", "gaming_evidence"}
    }


def list_columns(model):
    return [
        col
        for col in model.__table__.columns
        if col.name
        not in (
            "metadata_extra",
            "qualification",
            "description",
            "thumbnail",
            "gaming_evidence",
        )
    ]


def serialize_mapping(row):
    return {
        key: str(value)
        if key in ("id", "aid", "cid", "creator_id") and value is not None
        else value
        for key, value in row.items()
    }


def category_condition(value):
    if value == "__missing__":
        return Video.category.is_(None)
    if value.startswith("tid:") and value[4:].isdigit():
        return func.substring(Video.gaming_evidence, r"tid=(\d+)") == value[4:]
    return Video.category == value


class Filters:
    def __init__(
        self,
        q: str = Query("", max_length=100),
        game: str = Query("", max_length=100),
        category: str = Query("", max_length=100),
        start: date | None = None,
        end: date | None = None,
        min_duration: int = Query(0, ge=0, le=599),
        max_duration: int = Query(599, ge=1, le=599),
        min_views: int = Query(0, ge=0),
        creator_id: int | None = Query(None, ge=1),
    ):
        if end and start and end < start:
            raise HTTPException(422, "结束日期必须不早于开始日期")
        if min_duration > max_duration:
            raise HTTPException(422, "最小时长必须不大于最大时长")
        self.q = q
        self.game = game
        self.category = category
        self.start = start
        self.end = end
        self.min_duration = min_duration
        self.max_duration = max_duration
        self.min_views = min_views
        self.creator_id = creator_id

    def query(self):
        query = select(Video).join(Account, Video.creator_id == Account.id)
        if self.q:
            escaped = (
                self.q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            )
            query = query.where(
                or_(
                    Video.title.ilike(f"%{escaped}%", escape="\\"),
                    Video.id.ilike(f"%{escaped}%", escape="\\"),
                    Account.name.ilike(f"%{escaped}%", escape="\\"),
                )
            )
        if self.game:
            query = query.where(
                Video.game.is_(None)
                if self.game == "__missing__"
                else Video.game == self.game
            )
        if self.category:
            query = query.where(category_condition(self.category))
        # Bilibili research dates follow Asia/Shanghai (UTC+8), independent of workstation timezone.
        china = timezone(timedelta(hours=8))
        if self.start:
            query = query.where(
                Video.published_at
                >= datetime.combine(self.start, datetime.min.time(), tzinfo=china)
            )
        if self.end:
            query = query.where(
                Video.published_at
                <= datetime.combine(self.end, datetime.max.time(), tzinfo=china)
            )
        query = query.where(
            Video.duration >= self.min_duration, Video.duration <= self.max_duration
        )
        if self.min_views:
            query = query.where(Video.views >= self.min_views)
        if self.creator_id:
            query = query.where(Video.creator_id == self.creator_id)
        return query


@router.get("/health")
def health(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        raise HTTPException(503, "PostgreSQL 不可用，请检查 docker compose")
    return {"status": "ok", "database": "PostgreSQL", "time": utcnow()}


@router.get("/options")
def options(db: Session = Depends(get_db)):
    return {
        "accounts": [
            {"id": str(mid), "name": name}
            for mid, name in db.execute(
                select(Account.id, Account.name).order_by(Account.name)
            )
        ],
        "category_ids": [
            value
            for value in db.scalars(
                select(func.substring(Video.gaming_evidence, r"tid=(\d+)")).distinct()
            )
            if value is not None
        ],
        "games": db.scalars(
            select(Video.game)
            .distinct()
            .where(Video.game.is_not(None))
            .order_by(Video.game)
        ).all(),
        "categories": db.scalars(
            select(Video.category)
            .distinct()
            .where(Video.category.is_not(None))
            .order_by(Video.category)
        ).all(),
        "metrics": METRICS,
        "account_metrics": ACCOUNT_METRICS,
    }


@router.get("/overview")
def overview(filters: Filters = Depends(), db: Session = Depends(get_db)):
    result = dict(
        read_cached(
            db,
            ("overview", str(filters.__dict__)),
            lambda: analyze(db, "overview", filters.query()),
        )
    )
    return result


@router.get("/videos")
def videos(
    filters: Filters = Depends(),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    sort: Literal[
        "views", "likes", "comments", "duration", "published_at", "collected_at"
    ] = "views",
    direction: Literal["asc", "desc"] = "desc",
    db: Session = Depends(get_db),
):
    query = filters.query()
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    column = getattr(Video, sort)
    query = query.order_by(
        (column.asc() if direction == "asc" else column.desc()).nullslast(), Video.id
    )
    rows = (
        db.execute(
            query.with_only_columns(*list_columns(Video))
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        .mappings()
        .all()
    )
    names = dict(
        db.execute(
            select(Account.id, Account.name).where(
                Account.id.in_([r["creator_id"] for r in rows])
            )
        ).all()
    )
    return {
        "items": [
            {**serialize_mapping(r), "creator_name": names.get(r["creator_id"])}
            for r in rows
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


def account_query(q="", min_followers=None, max_followers=None, verified=None):
    if (
        min_followers is not None
        and max_followers is not None
        and min_followers > max_followers
    ):
        raise HTTPException(422, "最低粉丝数必须不大于最高粉丝数")
    query = select(Account)
    if q:
        escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        query = query.where(
            or_(
                Account.name.ilike(f"%{escaped}%", escape="\\"),
                func.cast(Account.id, String).ilike(f"%{escaped}%", escape="\\"),
            )
        )
    if min_followers is not None:
        query = query.where(Account.followers >= min_followers)
    if max_followers is not None:
        query = query.where(Account.followers <= max_followers)
    if verified is True:
        query = query.where(
            Account.verification.is_not(None), Account.verification != ""
        )
    if verified is False:
        query = query.where(Account.verification == "")
    return query


@router.get("/accounts")
def accounts(
    q: str = Query("", max_length=100),
    min_followers: int | None = Query(None, ge=0),
    max_followers: int | None = Query(None, ge=0),
    verified: bool | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    sort: Literal["followers", "video_count", "collected_at", "id"] = "followers",
    direction: Literal["asc", "desc"] = "desc",
    db: Session = Depends(get_db),
):
    query = account_query(q, min_followers, max_followers, verified)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    col = getattr(Account, sort)
    rows = (
        db.execute(
            query.with_only_columns(*list_columns(Account))
            .order_by(
                (col.asc() if direction == "asc" else col.desc()).nullslast(),
                Account.id,
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        .mappings()
        .all()
    )
    ids = [r["id"] for r in rows]
    observed = dict(
        db.execute(
            select(Video.creator_id, func.count(Video.id))
            .where(Video.creator_id.in_(ids))
            .group_by(Video.creator_id)
        ).all()
    )
    return {
        "items": [
            {
                **serialize_mapping(r),
                "collected_videos": observed.get(r["id"], 0),
                "url": f"https://space.bilibili.com/{r['id']}",
            }
            for r in rows
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/analytics/{module}")
def analytics(
    module: Literal[
        "descriptive",
        "correlation",
        "comparison",
        "trends",
        "engagement",
        "text",
        "quality",
    ],
    filters: Filters = Depends(),
    x: Literal[tuple(dict.fromkeys([*METRICS, *ACCOUNT_METRICS]))] = "duration",
    y: Literal[tuple(dict.fromkeys([*METRICS, *ACCOUNT_METRICS]))] = "comments",
    method: Literal["pearson", "spearman"] = "spearman",
    scope: Literal["videos", "accounts"] = "videos",
    export_format: Literal["json", "html"] = "json",
    group: Literal[
        "game", "category", "duration_group", "creator_size", "creator"
    ] = "game",
    text_source: Literal["all", "comments", "danmaku"] = "all",
    text_metric: Literal["count", "per_1000"] = "count",
    text_video: str | None = Query(None, pattern=r"^BV[0-9A-Za-z]{10}$"),
    db: Session = Depends(get_db),
):
    result = read_cached(
        db,
        (
            module,
            str(filters.__dict__),
            x,
            y,
            method,
            group,
            text_source,
            text_video,
            scope,
            text_metric,
        ),
        lambda: analyze(
            db,
            module,
            filters.query(),
            x,
            y,
            method,
            group,
            text_source,
            text_video,
            scope,
            text_metric,
        ),
    )

    if export_format == "html":
        from backend.visualization.report import render_report

        return HTMLResponse(
            render_report(result),
            headers={
                "Content-Disposition": f'attachment; filename="analysis-{module}.html"'
            },
        )
    return result


def csv_safe(value):
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        value = __import__("json").dumps(value, ensure_ascii=False)
    if isinstance(value, str) and value.lstrip().startswith(
        ("=", "+", "-", "@", "\t", "\r")
    ):
        return "'" + value
    return value


@router.get("/export/{dataset}")
def export(
    dataset: Literal["videos", "accounts"],
    filters: Filters = Depends(),
    min_followers: int | None = Query(None, ge=0),
    max_followers: int | None = Query(None, ge=0),
    verified: bool | None = None,
    db: Session = Depends(get_db),
):
    model = Video if dataset == "videos" else Account
    query = (
        filters.query()
        if dataset == "videos"
        else account_query(filters.q, min_followers, max_followers, verified)
    )

    def generate():
        stream = io.StringIO()
        writer = csv.writer(stream)
        yield "\ufeff"
        columns = [
            c.name
            for c in model.__table__.columns
            if c.name not in {"qualification", "gaming_evidence"}
        ]
        writer.writerow(columns)
        yield stream.getvalue()
        stream.seek(0)
        stream.truncate(0)
        for row in db.scalars(
            query.order_by(model.id).execution_options(yield_per=500)
        ):
            item = serialize(row)
            writer.writerow([csv_safe(item[key]) for key in columns])
            yield stream.getvalue()
            stream.seek(0)
            stream.truncate(0)

    return StreamingResponse(
        generate(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="gamescope-{dataset}.csv"'
        },
    )


@router.get("/export-figure")
def export_figure(
    filters: Filters = Depends(),
    metric: Literal[tuple(METRICS)] = "duration",
    db: Session = Depends(get_db),
):
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    _, v = load_frames(db, filters.query())
    values = v[metric].dropna()
    if values.empty:
        raise HTTPException(409, "没有可导出的有效样本")
    fig = Figure(figsize=(10, 5), dpi=160)
    FigureCanvasAgg(fig)
    import numpy as np

    ax = fig.subplots()
    bins = min(60, max(5, int(np.sqrt(len(values)))))
    ax.hist(values.to_numpy(), bins=bins, color="#17a9dc", edgecolor="white")
    ax.set_title(f"Video sample | {metric} distribution (n={len(values)})")
    ax.set_xlabel(metric)
    ax.set_ylabel("Videos")
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    buf.seek(0)
    return Response(
        buf.getvalue(),
        media_type="image/png",
        headers={
            "Content-Disposition": f'attachment; filename="gamescope-{metric}.png"'
        },
    )

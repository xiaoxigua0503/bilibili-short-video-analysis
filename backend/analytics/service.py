import json

import numpy as np
import pandas as pd
from scipy import stats
from sqlalchemy import func, select

from backend.analytics.game_context import SCOPE_LABELS
from backend.config import COMMENT_LIMIT
from backend.database.models import Account, Comment, Danmaku, Video
from backend.visualization.charts import (
    bar,
    concentration,
    distribution,
    group_bar,
    heatmap,
    line,
    posting_heatmap,
    rate_heatmap,
    scatter,
    wordcloud,
)

METRICS = {
    "duration": "时长（秒）",
    "views": "播放量",
    "likes": "点赞",
    "favorites": "收藏",
    "shares": "分享",
    "comments": "评论",
    "danmaku": "弹幕",
    "coins": "投币",
}
ACCOUNT_METRICS = {
    "followers": "粉丝数",
    "video_count": "平台投稿数",
    "following": "关注数",
    "total_views": "账号累计播放",
    "total_likes": "账号累计获赞",
    "level": "等级",
}
INTERACTIONS = ["likes", "favorites", "shares", "comments", "danmaku", "coins"]


def clean(value):
    """JSON-safe conversion: no NaN/Infinity ever leave the API."""
    return (
        json.loads(
            json.dumps(value, ensure_ascii=False, default=str),
            parse_constant=lambda _: None,
        )
        if not isinstance(value, pd.DataFrame)
        else json.loads(
            value.to_json(orient="records", date_format="iso", force_ascii=False)
        )
    )


def load_frames(db, video_query=None):
    query = video_query if video_query is not None else select(Video)
    video_columns = [
        c
        for c in Video.__table__.columns
        if c.name not in ("metadata_extra", "description", "thumbnail")
    ]
    vs = (
        db.execute(
            query.with_only_columns(
                *video_columns,
                Video.metadata_extra["game_classification"]["status"]
                .as_string()
                .label("game_status"),
                Video.metadata_extra["game_classification"]["confidence"]
                .as_string()
                .label("game_confidence"),
            ).order_by(Video.id)
        )
        .mappings()
        .all()
    )
    v = pd.DataFrame(
        [dict(row) for row in vs],
        columns=[c.name for c in Video.__table__.columns]
        + ["game_status", "game_confidence"],
    )
    accounts = (
        db.scalars(select(Account).where(Account.id.in_(v.creator_id.tolist()))).all()
        if len(v)
        else []
    )
    a = pd.DataFrame(
        [
            {c.name: getattr(row, c.name) for c in Account.__table__.columns}
            for row in accounts
        ],
        columns=[c.name for c in Account.__table__.columns],
    )
    for key in METRICS:
        v[key] = pd.to_numeric(v[key], errors="coerce")
    for key in ACCOUNT_METRICS:
        a[key] = pd.to_numeric(a[key], errors="coerce")
    v["published_at"] = pd.to_datetime(v.published_at, utc=True, errors="coerce")
    v["collected_at"] = pd.to_datetime(v.collected_at, utc=True, errors="coerce")
    a["created_at"] = pd.to_datetime(a.created_at, utc=True, errors="coerce")
    v["engagement_rate"] = (
        v[INTERACTIONS]
        .sum(axis=1, min_count=len(INTERACTIONS))
        .div(v.views.where(v.views > 0))
        .mul(100)
    )
    v["save_share_coin_per_1000"] = (
        v[["favorites", "shares", "coins"]]
        .sum(axis=1, min_count=3)
        .div(v.views.where(v.views > 0))
        .mul(1000)
    )
    v["game_status"] = v.game_status.fillna(
        v.game.map(lambda g: "identified" if pd.notna(g) else "insufficient")
    )
    v["game_confidence"] = v.game_confidence.fillna(
        v.game_status.map(lambda s: "high" if s == "identified" else "low")
    )
    snapshot_at = (
        pd.to_datetime(v.enriched_at, utc=True, errors="coerce")
        .astype("datetime64[ns, UTC]")
        .fillna(v.collected_at.astype("datetime64[ns, UTC]"))
    )
    v["age_days"] = (snapshot_at - v.published_at).dt.total_seconds().div(86400)
    v.loc[v.age_days < 0, "age_days"] = np.nan
    for metric in INTERACTIONS:
        v[f"{metric}_per_1000"] = v[metric].div(v.views.where(v.views > 0)).mul(1000)
    if len(a):
        v = v.merge(
            a[["id", "name", "followers"]],
            left_on="creator_id",
            right_on="id",
            how="left",
            suffixes=("", "_account"),
        )
    else:
        v["name"] = pd.Series(dtype="str")
        v["followers"] = pd.Series(dtype="float")
    return a, v


def records(frame):
    return json.loads(
        frame.to_json(orient="records", date_format="iso", force_ascii=False)
    )


def text_availability(db, videos):
    """No local text is distinct from a platform counter reporting zero."""
    output = {}
    for source, model in (("comments", Comment), ("danmaku", Danmaku)):
        identities = set(db.scalars(select(model.video_id).where(model.video_id.in_(videos.id.tolist())).distinct()))
        missing = ~videos.id.isin(identities)
        output[source] = {
            "covered_videos": int((~missing).sum()),
            "platform_positive_without_text": int((missing & videos[source].gt(0)).sum()),
            "platform_zero_without_text": int((missing & videos[source].eq(0)).sum()),
            "platform_missing_without_text": int((missing & videos[source].isna()).sum()),
        }
    return output


def descriptive(frame, metrics):
    if frame.empty:
        return []
    output = []
    for key, label in metrics.items():
        values = frame[key].dropna()
        if len(values):
            output.append(
                {
                    "metric": label,
                    "n": int(values.count()),
                    "missing": int(frame[key].isna().sum()),
                    "mean": float(values.mean()),
                    "median": float(values.median()),
                    "std": float(values.std()) if len(values) > 1 else None,
                    "min": float(values.min()),
                    "q25": float(values.quantile(0.25)),
                    "q75": float(values.quantile(0.75)),
                    "max": float(values.max()),
                }
            )
        else:
            output.append(
                {
                    "metric": label,
                    "n": 0,
                    "missing": len(frame),
                    "mean": None,
                    "median": None,
                    "std": None,
                    "min": None,
                    "q25": None,
                    "q75": None,
                    "max": None,
                }
            )
    return output


def grouped(v, field):
    if v.empty:
        return pd.DataFrame()
    copy = v.copy()
    copy[field] = copy[field].astype("string").fillna("未知")
    copy["views_creator"] = copy.creator_id.where(copy.views.notna())
    copy["engagement_creator"] = copy.creator_id.where(copy.engagement_rate.notna())
    copy["save_share_coin_creator"] = copy.creator_id.where(copy.save_share_coin_per_1000.notna())
    return (
        copy.groupby(field, observed=True, dropna=False)
        .agg(
            videos=("id", "count"),
            creators=("creator_id", "nunique"),
            mean_views=("views", "mean"),
            median_views=("views", "median"),
            mean_engagement=("engagement_rate", "mean"),
            median_engagement=("engagement_rate", "median"),
            median_age_days=("age_days", "median"),
            q25_views=("views", lambda x: x.quantile(0.25)),
            q75_views=("views", lambda x: x.quantile(0.75)),
            engagement_n=("engagement_rate", "count"),
            views_n=("views", "count"),
            views_creators=("views_creator", "nunique"),
            engagement_creators=("engagement_creator", "nunique"),
            median_save_share_coin=("save_share_coin_per_1000", "median"),
            save_share_coin_n=("save_share_coin_per_1000", "count"),
            save_share_coin_creators=("save_share_coin_creator", "nunique"),
        )
        .reset_index()
        .sort_values("videos", ascending=False)
    )


def analyze(
    db,
    module,
    video_query=None,
    x="duration",
    y="comments",
    method="spearman",
    group="game",
    text_source="all",
    text_video=None,
    scope="videos",
    text_metric="count",
):
    a, v = load_frames(db, video_query)
    result = {
        "module": module,
        "sample": {"accounts": len(a), "videos": len(v)},
        "charts": [],
        "tables": {},
        "notes": [],
        "findings": [],
    }
    charts = result["charts"]
    tables = result["tables"]
    notes = result["notes"]
    if module == "overview":
        total_views = v.views.sum(min_count=1)
        result["metrics"] = {
            "accounts": len(a),
            "videos": len(v),
            "views": None if pd.isna(total_views) else int(total_views),
            "engagement": None
            if not v.engagement_rate.notna().any()
            else float(v.engagement_rate.mean()),
            "engagement_n": int(v.engagement_rate.count()),
            "median_views": float(v.views.median()) if v.views.notna().any() else None,
            "median_duration": float(v.duration.median()) if len(v) else None,
            "earliest_published": v.published_at.min().isoformat()
            if v.published_at.notna().any()
            else None,
            "latest_published": v.published_at.max().isoformat()
            if v.published_at.notna().any()
            else None,
        }
        for kind, model in (("comments", Comment), ("danmaku", Danmaku)):
            count, covered = db.execute(
                select(
                    func.count(model.id), func.count(func.distinct(model.video_id))
                ).where(model.video_id.in_(v.id.tolist()))
            ).one()
            result["metrics"][kind] = count
            result["metrics"][
                "comment_videos" if kind == "comments" else "danmaku_videos"
            ] = covered
        if len(v):
            g = v.loc[
                v.game.notna() & ~v.game.isin(SCOPE_LABELS), "game"
            ].value_counts()
            top = g.head(10)
            if len(g) > 10:
                top.loc["其他游戏"] = g.iloc[10:].sum()
            charts.append(
                group_bar(
                    "游戏视频数量分布",
                    top.index,
                    top.tolist(),
                    subtitle="按视频数量展示前10个游戏及其他游戏",
                )
            )
            dates = (
                v.published_at.dt.tz_convert("Asia/Shanghai")
                .dt.strftime("%Y-%m")
                .value_counts()
                .sort_index()
            )
            if len(dates):
                dates = dates.reindex(
                    pd.period_range(
                        dates.index.min(), dates.index.max(), freq="M"
                    ).astype(str),
                    fill_value=0,
                )
            charts.append(
                line("样本发布时间分布", dates.index, {"视频数": dates.tolist()})
            )
            tables["热门视频"] = records(
                v.sort_values("views", ascending=False).head(10)[
                    ["id", "title", "game", "name", "views", "likes", "duration", "url"]
                ]
            )
        notes.append(
            "样本按 UP 主筛选，先过滤归属/游戏/时长，每人取播放量最高的 10 条合格游戏短视频；候选账号不计入样本。数量指标为当前筛选范围。"
        )
    elif module == "descriptive":
        tables["视频描述统计"] = descriptive(v, METRICS)
        tables["账号描述统计"] = descriptive(a, ACCOUNT_METRICS)
        if v.views.notna().any():
            charts.append(
                distribution(
                    "播放量分布：观察长尾",
                    {"全部视频": v.views.dropna().tolist()},
                    logarithmic=True,
                )
            )
        if len(v):
            labels = ["0–60 秒", "60–180 秒", "180–300 秒", "300–600 秒"]
            bins = pd.cut(
                v.duration, [0, 60, 180, 300, 600], right=False, labels=labels
            ).value_counts(sort=False)
            charts.append(bar("视频时长分布", bins.index, bins.tolist()))
        if a.followers.notna().any():
            labels = ["<1千", "1千–1万", "1万–10万", "10万–100万", "≥100万"]
            bins = pd.cut(
                a.followers,
                [0, 1000, 10000, 100000, 1000000, np.inf],
                right=False,
                labels=labels,
            ).value_counts(sort=False)
            charts.append(bar("创作者粉丝规模", bins.index, bins.tolist(), "账号数"))
        if v.views.notna().any():
            bins = pd.cut(
                v.views,
                [0, 1000, 10000, 100000, 1000000, 10000000, np.inf],
                right=False,
                labels=[
                    "<1千",
                    "1千–1万",
                    "1万–10万",
                    "10万–100万",
                    "100万–1千万",
                    "≥1千万",
                ],
            ).value_counts(sort=False)
            charts.append(
                bar(
                    "视频播放规模分布",
                    bins.index,
                    bins.tolist(),
                    "视频数",
                    "平台累计播放；缺失值不进入分箱",
                )
            )
        if a.level.notna().any():
            levels = a.level.dropna().astype(int).value_counts().sort_index()
            charts.append(bar("账号等级分布", levels.index, levels.tolist(), "账号数"))
        if len(a):
            verified = a.verification.fillna("").astype(str).str.strip().ne("")
            tables["账号资料覆盖"] = [
                {"metric": "有公开认证信息", "n": int(verified.sum()), "total": len(a)},
                {
                    "metric": "可用建立时间",
                    "n": int(a.created_at.notna().sum()),
                    "total": len(a),
                },
            ]
    elif module == "correlation":
        metrics = ACCOUNT_METRICS if scope == "accounts" else METRICS
        frame = a if scope == "accounts" else v
        if x not in metrics or y not in metrics:
            from fastapi import HTTPException

            raise HTTPException(422, "所选变量不属于当前分析对象")
        names = list(metrics)
        corr = frame[names].corr(method=method, min_periods=3)
        common = frame[names].notna().astype(int)
        common_counts = common.T @ common
        triples = [
            [i, j, round(float(corr.iloc[j, i]), 3), int(common_counts.iloc[j, i])]
            for i in range(len(names))
            for j in range(len(names))
            if pd.notna(corr.iloc[j, i])
        ]
        if triples:
            charts.append(
                heatmap(
                    f"{method.title()} 相关系数矩阵",
                    [metrics[k] for k in names],
                    triples,
                )
            )
        pairs = frame[[x, y]].dropna() if x != y else pd.DataFrame()
        coefficient = pvalue = None
        if (
            len(pairs) >= 3
            and pairs.iloc[:, 0].nunique() > 1
            and pairs.iloc[:, 1].nunique() > 1
        ):
            test = (
                stats.pearsonr(pairs.iloc[:, 0].to_numpy(), pairs.iloc[:, 1].to_numpy())
                if method == "pearson"
                else stats.spearmanr(
                    pairs.iloc[:, 0].to_numpy(), pairs.iloc[:, 1].to_numpy()
                )
            )
            coefficient = float(test.statistic)
            pvalue = float(test.pvalue)
            charts.append(
                scatter(
                    f"{metrics[x]}与{metrics[y]}",
                    pairs.iloc[
                        np.linspace(0, len(pairs) - 1, min(2000, len(pairs)), dtype=int)
                    ]
                    .to_numpy()
                    .tolist(),
                    metrics[x],
                    metrics[y],
                )
            )
        result["test"] = {
            "n": len(pairs),
            "coefficient": coefficient,
            "p_value": pvalue,
            "method": method,
            "x": metrics[x],
            "y": metrics[y],
        }
        common = frame[names].notna().astype(int)
        tables["相关矩阵共同有效样本量"] = records(
            (common.T @ common)
            .rename(columns=metrics)
            .assign(指标=[metrics[k] for k in names])
        )
        tables["相关矩阵"] = records(
            corr.rename(columns=metrics).assign(指标=[metrics[k] for k in names])
        )
        notes.extend(
            [
                "使用每对变量的共同非缺失样本；至少 3 个样本且变量非恒定。",
                "相关不表示因果；同账号视频并非独立观测，未控制账号聚类、投稿年龄与多重检验，p 值仅作探索。",
            ]
        )
    elif module == "comparison":
        result["group"] = group
        if len(v):
            v["duration_group"] = pd.cut(
                v.duration,
                [0, 60, 180, 300, 600],
                right=False,
                labels=["<1分钟", "1–3分钟", "3–5分钟", "5–10分钟"],
            ).astype("str")
            v["creator_size"] = (
                pd.cut(
                    v.followers,
                    [0, 1000, 10000, 100000, 1000000, np.inf],
                    right=False,
                    labels=["<1千", "1千–1万", "1万–10万", "10万–100万", "≥100万"],
                )
                .astype("string")
                .fillna("未知")
            )
            if group == "category":
                tids = v.gaming_evidence.str.extract(r"tid=(\d+)", expand=False)
                v["category"] = v.category.fillna(
                    tids.map(
                        lambda tid: (
                            f"分区 ID {tid}（名称不可用）" if pd.notna(tid) else "未知"
                        )
                    )
                )
                notes.append(
                    "分区名缺失时按采集证据中的真实 tid 分组；显示 ID 而不推断名称，原始 category 仍为 NULL。"
                )
            if group == "creator":
                v["creator"] = (
                    v.name.fillna("未知") + " (" + v.creator_id.astype(str) + ")"
                )
            comparison = v.copy()
            if group == "game":
                comparison = v[v.game.notna() & ~v.game.isin(SCOPE_LABELS)].copy()
                notes.append(
                    f"游戏比较包含 {len(comparison):,} 条视频；综合、行业工具及非游戏内容不参与游戏排名。"
                )
            g = grouped(comparison, group)
            if not g.empty:
                g["comparison_eligible"] = (
                    (g.views_n >= 10)
                    & (g.views_creators >= (3 if group == "game" else 1))
                    & g[group].ne("未知")
                )
                if group in {"duration_group", "creator_size"}:
                    order = (
                        ["<1分钟", "1–3分钟", "3–5分钟", "5–10分钟", "未知"]
                        if group == "duration_group"
                        else [
                            "<1千",
                            "1千–1万",
                            "1万–10万",
                            "10万–100万",
                            "≥100万",
                            "未知",
                        ]
                    )
                    g = (
                        g.set_index(group)
                        .reindex([key for key in order if key in g[group].values])
                        .reset_index()
                    )
                else:
                    g = g.sort_values(
                        ["median_views", group]
                        if group == "creator"
                        else ["videos", group],
                        ascending=[False, True],
                        na_position="last",
                    )
                tables["分组对比"] = records(g)
                shown = g[g.comparison_eligible].head(20)
                if not shown.empty:
                    labels = [
                        f"{row[group]} · 播放n={row['views_n']}, UP={row['views_creators']}"
                        for row in records(shown)
                    ]
                    charts.append(
                        group_bar(
                            "各组播放中位数",
                            labels,
                            shown.median_views.tolist(),
                            "播放中位数",
                            "每组至少10条；游戏组至少3个账号；前20组",
                        )
                    )
                    valid_engagement = (shown.engagement_n >= 10) & (
                        shown.engagement_creators >= (3 if group == "game" else 1)
                    )
                    if valid_engagement.any():
                        charts.append(
                            group_bar(
                                "各组互动率中位数",
                                [
                                    f"{row[group]} · 有效 n={row['engagement_n']}"
                                    for row in records(shown[valid_engagement])
                                ],
                                shown.loc[
                                    valid_engagement, "median_engagement"
                                ].tolist(),
                                "互动率 %",
                                "每组至少10条完整互动样本；播放>0",
                            )
                        )
                    supported_actions = (shown.save_share_coin_n >= 10) & (
                        shown.save_share_coin_creators >= (3 if group == "game" else 1)
                    )
                    if supported_actions.any():
                        action_rows = shown[supported_actions]
                        charts.append(group_bar(
                            "各组收藏、分享与投币表现",
                            [f"{row[group]} · 有效n={row['save_share_coin_n']}, UP={row['save_share_coin_creators']}" for row in records(action_rows)],
                            action_rows.median_save_share_coin.tolist(),
                            "每千播放收藏+分享+投币",
                            "逐条视频合计三项事件，再取组内典型值；至少10条有效视频",
                        ))
                    charts.append(
                        distribution(
                            "各组播放分布与四分位距",
                            {
                                label: comparison.loc[
                                    comparison[group].astype(str) == str(key), "views"
                                ]
                                .dropna()
                                .tolist()
                                for label, key in zip(labels, shown[group])
                            },
                            logarithmic=True,
                        )
                    )
                    charts.append(
                        group_bar(
                            "各组样本量",
                            [
                                f"{row[group]} · UP={row['creators']}"
                                for row in records(shown)
                            ],
                            shown.videos.tolist(),
                        )
                    )
                    rate_columns = [f"{k}_per_1000" for k in INTERACTIONS]
                    rate_groups = comparison.groupby(group, observed=True)[rate_columns]
                    counts = rate_groups.count().reindex(shown[group])
                    creator_counts = pd.DataFrame(
                        {
                            column: comparison.loc[comparison[column].notna()]
                            .groupby(group, observed=True)
                            .creator_id.nunique()
                            for column in rate_columns
                        }
                    ).reindex(shown[group])
                    rates = (
                        rate_groups.median()
                        .reindex(shown[group])
                        .where(
                            (counts >= 10)
                            & (creator_counts >= (3 if group == "game" else 1))
                        )
                    )
                    if rates.notna().any().any():
                        charts.append(
                            rate_heatmap(
                                "各组每千播放互动中位数",
                                shown[group].astype(str).tolist(),
                                [METRICS[k] for k in INTERACTIONS],
                                rates.to_numpy().tolist(),
                                counts.to_numpy().tolist(),
                                creator_counts.to_numpy().tolist(),
                            )
                        )
                else:
                    notes.append("没有满足展示门槛的分组；完整结果保留在表格。")
                rate_columns = [f"{k}_per_1000" for k in INTERACTIONS]
                rate_stats = comparison.groupby(group, observed=True)[rate_columns].agg(
                    ["median", "count"]
                )
                tables["分组互动有效样本"] = [
                    {
                        group: str(key),
                        "metric": METRICS[k],
                        "median_rate": None
                        if pd.isna(row[(f"{k}_per_1000", "median")])
                        else float(row[(f"{k}_per_1000", "median")]),
                        "n": int(row[(f"{k}_per_1000", "count")]),
                    }
                    for key, row in rate_stats.iterrows()
                    for k in INTERACTIONS
                ]
            else:
                tables["分组对比"] = []
        notes.extend(
            [
                "每千播放互动按视频计算后取组内中位数，热图中有效 n<10 或有效账号不足门槛的格子留空。各项有效样本可能不同，中位数不相加；不是独立用户占比。账号内视频相关，组间差异不代表因果或平台排名。",
            ]
        )
    elif module == "trends":
        v["age_group"] = pd.cut(
            v.age_days,
            [0, 7, 30, 90, 365, 1095, np.inf],
            right=False,
            labels=["<7天", "7–30天", "30–90天", "90–365天", "1–3年", "≥3年"],
        ).astype("string")
        age = grouped(v[v.age_group.notna()], "age_group")
        if not age.empty:
            order = ["<7天", "7–30天", "30–90天", "90–365天", "1–3年", "≥3年"]
            age = (
                age.set_index("age_group")
                .reindex([k for k in order if k in age.age_group.values])
                .reset_index()
            )
            tables["采集时视频年龄"] = records(age)
            charts.append(
                bar(
                    "视频年龄与累计播放中位数",
                    [f"{r['age_group']} · 有效n={r['views_n']}" for r in records(age)],
                    age.median_views.where(age.views_n >= 10, None).tolist(),
                    "播放中位数",
                    "年龄=详情采集时间−发布时间；有效n<10留空",
                )
            )
            charts.append(
                bar(
                    "视频年龄与互动率中位数",
                    [f"{r['age_group']} · 有效n={r['engagement_n']}" for r in records(age)],
                    age.median_engagement.where(age.engagement_n >= 10, None).tolist(),
                    "互动率 %",
                    "完整互动有效n<10的年龄段留空",
                )
            )
        if v.published_at.notna().any():
            v["month"] = v.published_at.dt.tz_convert("Asia/Shanghai").dt.strftime(
                "%Y-%m"
            )
            g = (
                v.groupby("month")
                .agg(
                    videos=("id", "count"),
                    creators=("creator_id", "nunique"),
                    median_views=("views", "median"),
                    views_n=("views", "count"),
                    mean_engagement=("engagement_rate", "mean"),
                    engagement_n=("engagement_rate", "count"),
                )
                .reset_index()
            )
            calendar = pd.period_range(g.month.min(), g.month.max(), freq="M").astype(
                str
            )
            g = (
                g.set_index("month")
                .reindex(calendar)
                .rename_axis("month")
                .reset_index()
            )
            g[["videos", "creators", "engagement_n", "views_n"]] = (
                g[["videos", "creators", "engagement_n", "views_n"]].fillna(0).astype(int)
            )
            tables["发布月份队列"] = records(g)
            charts.append(
                line(
                    "每月发布样本的账号数",
                    g.month,
                    {"账号数": g.creators.tolist()},
                    "由样本发布时间统计，不代表账号全部投稿活动",
                )
            )
            charts.append(
                line("每月发布样本量", g.month, {"视频数": g.videos.tolist()})
            )
            charts.append(
                line(
                    "发布月份与当前播放量",
                    g.month,
                    {
                        "播放中位数": g.median_views.where(
                            g.views_n >= 10, None
                        ).tolist()
                    },
                    "每月播放有效n≥10；样本不足月份留空",
                )
            )
            hours = (
                v.published_at.dt.tz_convert("Asia/Shanghai")
                .dt.hour.value_counts()
                .reindex(range(24), fill_value=0)
            )
            charts.append(bar("投稿时段（北京时间）", hours.index, hours.tolist()))
            local = v.published_at.dropna().dt.tz_convert("Asia/Shanghai")
            timing = pd.crosstab(local.dt.day_of_week, local.dt.hour).reindex(index=range(7), columns=range(24), fill_value=0)
            charts.append(posting_heatmap([[hour, day, int(timing.loc[day, hour])] for day in range(7) for hour in range(24)]))
        if a.created_at.notna().any():
            years = a.created_at.dt.year.value_counts().sort_index()
            charts.append(
                bar("账号注册年份分布", years.index, years.tolist(), "账号数")
            )
        else:
            notes.append("账号建立时间暂无可用样本，无法分析账号成长或注册时间趋势。")
        notes.append(
            "以上为发布队列的当前累计指标，不是播放量的历史增长曲线；旧视频有更长曝光时间。"
        )
    elif module == "engagement":
        known = v.views.dropna()
        threshold = float(known.quantile(0.95)) if len(known) else None
        result["viral_threshold"] = threshold
        if len(v):
            tables["高传播视频"] = (
                records(
                    v[v.views >= threshold]
                    .sort_values("views", ascending=False)
                    .head(50)[
                        [
                            "id",
                            "title",
                            "name",
                            "game",
                            "views",
                            "likes",
                            "engagement_rate",
                            "duration",
                            "url",
                        ]
                    ]
                )
                if threshold is not None
                else []
            )
            g = (
                v.groupby(["creator_id", "name"], dropna=False)
                .agg(
                    videos=("id", "count"),
                    total_views=("views", lambda x: x.sum(min_count=1)),
                    median_views=("views", "median"),
                    mean_engagement=("engagement_rate", "mean"),
                    engagement_n=("engagement_rate", "count"),
                )
                .reset_index()
                .sort_values("total_views", ascending=False)
            )
            tables["创作者表现"] = records(g.head(50))
            charts.append(
                group_bar(
                    "创作者样本累计播放 TOP 10",
                    g.name.head(10),
                    g.total_views.head(10).tolist(),
                    "累计播放",
                )
            )
            if v.engagement_rate.notna().any():
                complete = v.loc[v.engagement_rate.notna()]
                rates = (
                    complete[INTERACTIONS].div(complete.views, axis=0).mul(100).mean()
                )
                tables["互动构成"] = [
                    {
                        "metric": METRICS[k],
                        "mean_rate": float(rates[k]),
                        "n": len(complete),
                    }
                    for k in INTERACTIONS
                ]
                charts.append(
                    bar(
                        "平均互动率的六项构成",
                        [METRICS[k] for k in INTERACTIONS],
                        rates.tolist(),
                        "平均贡献 / 百分点",
                        f"相同的 {len(complete)} 条完整视频；各项之和等于平均互动率",
                    )
                )
                pairs = v[["views", "engagement_rate"]].dropna()
                charts.append(
                    scatter(
                        "播放与互动率",
                        pairs.iloc[
                            np.linspace(
                                0, len(pairs) - 1, min(2000, len(pairs)), dtype=int
                            )
                        ]
                        .to_numpy()
                        .tolist(),
                        "播放量",
                        "互动率 %",
                    )
                )
        notes.extend(
            [
                "互动率 = (点赞+投币+收藏+分享+评论+弹幕) / 播放量 × 100%；六项全部可用且播放>0 才计算。它是事件比率，可大于 100%。",
                "高传播视频定义为筛选样本播放量的第 95 百分位及以上，非平台全量热门榜。",
            ]
        )
    elif module == "text":
        ids = v.id.tolist()
        from backend.analytics.text_index import summary

        sources = ["comments", "danmaku"] if text_source == "all" else [text_source]
        selected_ids = [
            identity for identity in ids if not text_video or identity == text_video
        ]
        selected_videos = v[v.id.isin(selected_ids)]
        result["sample"] = {"accounts": int(selected_videos.creator_id.nunique()), "videos": len(selected_ids)}
        result["text_metric"] = text_metric
        from collections import Counter

        volumes, counts, source_frequency, indexed = {}, Counter(), {}, True
        for source in sources:
            source_volumes, frequency, used_index = summary(db, selected_ids, [source])
            volumes.update(source_volumes)
            counts.update(frequency)
            source_frequency[source] = frequency
            indexed = indexed and used_index
        # Equal source denominators make comments and danmaku comparable even
        # when the collected danmaku corpus is much larger. Keep actual counts.
        terms = list(dict.fromkeys(word for source in sources for word, _ in
            sorted(((word, n) for word, n in source_frequency[source].items() if word != "回复"), key=lambda item: (-item[1], item[0]))[:6]))
        tables["分来源词频"] = [
            {"词语": word, "来源": {"comments": "评论/回复", "danmaku": "弹幕"}[source],
             "频次": source_frequency[source].get(word, 0), "来源文本数": volumes.get(source, 0),
             "每千条文本出现次数": source_frequency[source].get(word, 0) / volumes[source] * 1000}
            for word in terms for source in sources if volumes.get(source, 0)
        ]
        result["text_counts"] = {
            kind: volumes.get(kind, 0) for kind in ("comments", "danmaku")
        }
        result["text_indexed"] = indexed
        availability = text_availability(db, selected_videos)
        result["text_sources"] = [
            {"source": source, "stored_records": volumes.get(source, 0),
             **availability[source],
             "platform_events": int(safe_total) if pd.notna(safe_total := selected_videos[source].sum(min_count=1)) else None,
             **({"valid_progress_records": 0, "excluded_progress_records": volumes.get(source, 0)} if source == "danmaku" else {})}
            for source, model in (("comments", Comment), ("danmaku", Danmaku)) if source in sources
        ]
        freq = (
            pd.Series(dict(counts), dtype="int64").sort_values(ascending=False).head(80)
        )
        tables["高频词"] = [{"词语": k, "频次": int(n)} for k, n in freq.items()]
        if len(freq):
            charts.append(
                wordcloud(
                    [(k, int(n)) for k, n in freq.items()],
                    subtitle={
                        "all": "评论与弹幕合并；按原始词频统计",
                        "comments": "仅评论与回复语料",
                        "danmaku": "仅弹幕语料",
                    }[text_source],
                )
            )
            charts.append(
                group_bar("高频词 TOP 20", freq.index[:20], freq.iloc[:20].tolist(), "词频")
            )
        if text_source in ("all", "danmaku"):
            bucket = func.floor(Danmaku.offset_seconds / 10) * 10
            bins = db.execute(
                select(bucket, func.count())
                .join(Video, Video.id == Danmaku.video_id)
                .where(Danmaku.video_id.in_(selected_ids), Danmaku.offset_seconds >= 0, Danmaku.offset_seconds <= Video.duration)
                .group_by(bucket)
                .order_by(bucket)
            ).all()
            frame = pd.DataFrame(bins, columns=["seconds", "count"])
            if len(frame):
                frame = (
                    frame.set_index("seconds")
                    .reindex(range(0, int(frame.seconds.max()) + 10, 10), fill_value=0)
                    .rename_axis("seconds")
                    .reset_index()
                )
                charts.append(
                    bar(
                        "弹幕相对时间轴",
                        frame.seconds.astype(int).astype(str),
                        frame["count"].astype(int).tolist(),
                        "弹幕条数",
                        "10秒分箱，仅时长内弹幕；不同长度的视频按播放秒数对齐",
                    )
                )
        if text_source in ("all", "danmaku") and selected_ids:
            position = func.least(
                9, func.floor(Danmaku.offset_seconds * 10.0 / Video.duration)
            )
            per_video = db.execute(
                select(Danmaku.video_id, position.label("bucket"), func.count())
                .join(Video, Video.id == Danmaku.video_id)
                .where(
                    Video.id.in_(selected_ids),
                    Danmaku.offset_seconds >= 0,
                    Danmaku.offset_seconds <= Video.duration,
                )
                .group_by(Danmaku.video_id, position)
            ).all()
            covered = len({row[0] for row in per_video})
            if covered:
                covered_ids = {row[0] for row in per_video}
                durations = v.loc[v.id.isin(covered_ids), "duration"]
                for visual in charts:
                    if visual["title"] == "弹幕相对时间轴":
                        for row in visual["data"]:
                            eligible = int(durations.ge(int(row["分组"])).sum())
                            row["时长覆盖该区间的已采视频"] = eligible
                            row["每可覆盖视频已采弹幕"] = row["弹幕条数"] / eligible if eligible else None
                totals = [0] * 10
                contributors = [0] * 10
                for _, bucket_id, count in per_video:
                    totals[int(bucket_id)] += count
                    contributors[int(bucket_id)] += 1
                for source in result["text_sources"]:
                    if source["source"] == "danmaku":
                        source["valid_progress_records"] = sum(totals)
                        source["excluded_progress_records"] = source["stored_records"] - sum(totals)
                labels = [f"{i * 10}–{(i + 1) * 10}%" for i in range(10)]
                tables["弹幕标准化播放位置"] = [
                    {
                        "position": label,
                        "danmaku": count,
                        "videos": covered,
                        "mean_per_video": count / covered,
                        "有该段弹幕的视频数": contributors[index],
                    }
                    for index, (label, count) in enumerate(zip(labels, totals))
                ]
                charts.append(
                    bar(
                        "弹幕在视频进度中的分布",
                        labels,
                        [n / covered for n in totals],
                        "每视频平均已采弹幕",
                        f"按各视频时长对齐；分母固定为{covered}条有有效弹幕的视频",
                    )
                )
                notes.append(
                    "标准化弹幕位置按时长的10%分箱，包含零弹幕分箱，排除超出视频时长的记录；仅反映已采弹幕分布，不是观看留存率。"
                )
        notes.append(
            f"评论按热门排序采样，后期上限为每视频{COMMENT_LIMIT}条（含回复）；保留了较早最多100条的历史样本。平台累计计数与本地文本分别统计。"
        )
        notes.append(
            "词频不是情绪分类；不推断观众情绪。合并语料会受弹幕量主导，可切换来源分别观察；不删除原始文本中的重复表达。"
        )
    elif module == "quality":
        result["text_quality"] = text_availability(db, v)
        tables["视频字段缺失"] = [
            {
                "field": c,
                "字段": METRICS.get(
                    c,
                    {
                        "game": "游戏标签",
                        "category": "分区名称",
                        "published_at": "发布时间",
                        "tags": "平台标签",
                        "enriched_at": "详情采集时间",
                    }.get(c, c),
                ),
                "missing": int(v[c].isna().sum()),
                "total": len(v),
                "missing_pct": float(v[c].isna().mean() * 100) if len(v) else None,
            }
            for c in [
                "game",
                "category",
                "published_at",
                *METRICS,
                "tags",
                "enriched_at",
            ]
        ]
        tables["账号字段缺失"] = [
            {
                "field": c,
                "missing": int(a[c].isna().sum()),
                "total": len(a),
                "missing_pct": float(a[c].isna().mean() * 100) if len(a) else None,
            }
            for c in [
                "verification",
                "level",
                "tags",
                "followers",
                "video_count",
                "created_at",
            ]
        ]
        result["quality"] = {
            "video_duplicates": int(v.id.duplicated().sum()),
            "account_duplicates": int(a.id.duplicated().sum()),
            "invalid_duration": int(((v.duration <= 0) | (v.duration >= 600)).sum()),
        }
        if len(v):
            rows = tables["视频字段缺失"]
            charts.append(
                bar(
                    "视频字段缺失率",
                    [r["字段"] for r in rows],
                    [r["missing_pct"] for r in rows],
                    "缺失率 %",
                )
            )
        if len(a):
            rows = tables["账号字段缺失"]
            charts.append(bar("账号字段缺失率", [ACCOUNT_METRICS.get(r["field"], {"verification": "认证信息", "tags": "平台标签", "created_at": "注册时间"}.get(r["field"], r["field"])) for r in rows], [r["missing_pct"] for r in rows], "缺失率 %"))
        notes.extend(
            [
                "缺失率 = 缺失记录数 / 当前筛选记录数 × 100%。",
            ]
        )
    if v.empty:
        notes.append("当前筛选范围没有视频数据，请调整筛选条件。")
    if module in {"overview", "descriptive", "engagement"}:
        concentration_chart = concentration(v.views.dropna().tolist())
        if concentration_chart:
            charts.append(concentration_chart)
    if module == "comparison":
        order = {name: index for index, name in enumerate([
            "各组播放中位数", "各组互动率中位数", "各组收藏、分享与投币表现",
            "各组样本量", "各组播放分布与四分位距", "各组每千播放互动中位数",
        ])}
        charts.sort(key=lambda chart: order.get(chart["title"], len(order)))
        compact = [chart for chart in charts if not chart.get("wide")]
        if len(compact) % 2:
            compact[-1]["wide"] = True
    add_interpretation(result, a, v, module, scope)
    from backend.analytics.interpretation import add_chart_insights

    add_chart_insights(result, a, v, module, scope)
    from backend.analytics.visual_business import add_business_reading

    text_scope = v[v.id == text_video] if module == "text" and text_video else v
    add_business_reading(result, a, text_scope, module, scope)
    from backend.analytics.decision_views import consolidate

    consolidate(result, a, text_scope, module, scope)
    return clean(result)


def add_interpretation(result, accounts, videos, module, scope):
    titles = {
        "overview": "数据总览",
        "descriptive": "描述统计",
        "correlation": "相关性分析",
        "comparison": "对比分析",
        "trends": "时间趋势",
        "engagement": "传播与互动分析",
        "text": "评论与弹幕分析",
        "quality": "数据质量",
    }
    result["title"] = titles[module]
    findings = result["findings"]
    if videos.empty:
        return
    if module == "overview":
        single = videos.game.notna() & ~videos.game.isin(SCOPE_LABELS)
        findings.append(
            f"当前筛选包含 {len(accounts):,} 个账号、{len(videos):,} 条视频，覆盖 {videos.loc[single, 'game'].nunique()} 个游戏。"
        )
        if videos.views.notna().any():
            findings.append(
                f"播放量均值 {videos.views.mean():,.0f}，中位数 {videos.views.median():,.0f}；两者差异用于观察高播放样本对均值的影响。"
            )
    elif module == "descriptive":
        for frame, key, label in (
            (accounts, "followers", "账号粉丝数"),
            (videos, "views", "视频播放量"),
            (videos, "duration", "视频时长（秒）"),
        ):
            values = frame[key].dropna()
            if len(values):
                findings.append(
                    f"{label}：有效 n={len(values):,}，均值 {values.mean():,.2f}，中位数 {values.median():,.2f}，四分位区间 {values.quantile(0.25):,.2f}–{values.quantile(0.75):,.2f}。"
                )
    elif module == "correlation":
        test = result["test"]
        frame = accounts if scope == "accounts" else videos
        if test["coefficient"] is None:
            findings.append("所选变量有效样本不足或取值恒定，不能计算相关系数。")
        else:
            value = test["coefficient"]
            direction = "正" if value > 0 else "负" if value < 0 else "零"
            findings.append(
                f"{test['x']}与{test['y']}的 {test['method'].title()} 系数为 {value:.3f}（{direction}相关），共同有效 n={test['n']:,}/{len(frame):,}。该结果描述样本内关联，不证明因果关系。"
            )
    elif module == "comparison":
        rows = result["tables"].get("分组对比", [])
        eligible = [
            row
            for row in rows
            if row.get("comparison_eligible") and row["median_views"] is not None
        ]
        if eligible:
            top = max(eligible, key=lambda row: row["median_views"])
            key = result["group"]
            findings.append(
                f"共有 {len(rows):,} 组，{len(eligible):,} 组达到有效样本与账号门槛。其中，{top[key]} 的播放中位数最高（{top['median_views']:,.0f}，n={top['videos']:,}）。不同组的规模与发布时间可能不同。"
            )
        findings.append(
            "同时报告四分位距、中位数、视频数、账号数和视频年龄。图表展示达到门槛的前20组，完整分组结果可在表格查看或导出。"
        )
    elif module == "trends":
        rows = result["tables"].get("发布月份队列", [])
        if rows:
            peak = max(rows, key=lambda row: row["videos"])
            findings.append(
                f"样本发布覆盖 {rows[0]['month']} 至 {rows[-1]['month']}，其中 {peak['month']} 的样本视频最多（{peak['videos']:,} 条，来自 {peak['creators']:,} 个账号）。"
            )
        findings.append(
            f"账号建立时间可用 {accounts.created_at.notna().sum():,}/{len(accounts):,}；没有历史粉丝/播放快照，不能绘制账号成长或累计播放增长曲线。"
        )
    elif module == "engagement":
        if videos.engagement_rate.notna().any():
            values = videos.engagement_rate.dropna()
            findings.append(
                f"完整互动指标的 {len(values):,} 条视频，互动率均值为 {values.mean():.2f}%，中位数为 {values.median():.2f}%。"
            )
        threshold = result.get("viral_threshold")
        if threshold is not None:
            findings.append(
                f"当前样本播放量 P95 为 {threshold:,.0f}，达到该阈值的视频有 {int(videos.views.ge(threshold).sum()):,} 条；这不是平台热门榜。"
            )
    elif module == "text":
        volume = result["text_counts"]
        findings.append(
            f"本次分析 {volume['comments']:,} 条评论/回复及 {volume['danmaku']:,} 条弹幕；按来源、视频和当前筛选范围取交集。"
        )
        words = result["tables"].get("高频词", [])
        if words:
            findings.append(
                "出现最多的词语："
                + "、".join(f"{r['词语']}（{r['频次']:,}）" for r in words[:5])
                + "。数字为词语出现次数，不是人数或视频数。"
            )
        result["notes"].append("词频按出现次数统计，展示前80项；弹幕按播放位置分组。")
    elif module == "quality":
        findings.append(
            f"当前筛选的账号重复ID {accounts.id.duplicated().sum()}，视频重复ID {videos.id.duplicated().sum()}，非法时长 {((videos.duration <= 0) | (videos.duration >= 600)).sum()}。缺失值保留 NULL，不填充为0。"
        )

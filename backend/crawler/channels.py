"""Channel-first sampling. Inventories and checkpoints never inflate research counts."""

import re
from sqlalchemy import select, func, delete
from backend.crawler.client import AccessRestricted
from backend.crawler.normalize import (
    integer,
    timestamp,
    duration,
    GAME_TIDS,
    normalize_detail,
    ValidationFailure,
)
from backend.database.models import Account, Video, Candidate, Archive, StageState, utcnow
from backend.database.repository import upsert
from backend.config import TARGET_CHANNELS, VIDEOS_PER_CHANNEL

STAGES = (
    "discovery",
    "video_list",
    "qualification",
    "account_enrichment",
    "video_enrichment",
    "comments",
    "danmaku",
    "validation",
)
PER_CHANNEL = VIDEOS_PER_CHANNEL
PRIMARY_RATIO = 0.70


def state(db, stage, scope):
    key = f"{stage}:{scope}"
    row = db.get(StageState, key)
    if row is None:
        row = StageState(id=key, stage=stage, scope=str(scope), checkpoint={})
        db.add(row)
        db.flush()
    return row


def public_card(row):
    return {
        k: row[k]
        for k in (
            "mid",
            "uname",
            "usign",
            "fans",
            "videos",
            "upic",
            "level",
            "official_verify",
            "verify_info",
        )
        if k in row
    }


def profile_record(mid, profile, source):
    """Zero-valued hidden creation dates are NULL; counters are zero only if observed."""
    official = profile.get("official") or profile.get("official_verify") or {}
    face = profile.get("face") or profile.get("upic")
    return dict(
        id=mid,
        name=profile.get("name") or profile.get("uname"),
        source=source,
        profile_url=f"https://space.bilibili.com/{mid}",
        avatar=("https:" + face if face and face.startswith("//") else face),
        description=profile.get("sign", profile.get("usign")),
        verification=official.get("title") or official.get("desc") or None,
        level=integer(profile.get("level")),
        followers=integer(profile.get("follower", profile.get("fans"))),
        following=integer(profile.get("following")),
        video_count=integer(profile.get("video", profile.get("videos"))),
        total_views=integer((profile.get("archive") or {}).get("view")),
        total_likes=integer(profile.get("likes")),
        tags=profile.get("tags") or None,
        created_at=timestamp(profile.get("jointime")),
        metadata_extra={
            k: profile[k]
            for k in ("official", "official_verify", "sex", "is_senior_member", "_sources")
            if k in profile
        },
    )


def merge_profile(candidate, packets):
    profile = dict(candidate.profile or {})
    sources = dict(profile.get("_sources", {}))
    found = set()
    for r in packets:
        if r.get("code") != 0 or not isinstance(r.get("data"), dict):
            continue
        data, path = r["data"], r["path"]
        if str(r.get("params", {}).get("mid", data.get("mid", ""))) != str(candidate.id):
            continue
        sources[path] = {
            "collected_at": utcnow().isoformat(),
            "source": f"https://space.bilibili.com/{candidate.id}",
        }
        if path.endswith("/acc/info") and integer(data.get("mid")) == candidate.id:
            profile.update(
                {
                    k: data[k]
                    for k in (
                        "mid",
                        "name",
                        "face",
                        "sign",
                        "level",
                        "jointime",
                        "official",
                        "tags",
                        "sex",
                        "is_senior_member",
                    )
                    if k in data
                }
            )
            found.add("profile")
        elif path.endswith("/relation/stat"):
            profile.update({k: data[k] for k in ("follower", "following") if k in data})
            found.add("relations")
        elif path.endswith("/navnum"):
            if "video" in data:
                profile["video"] = data["video"]
            found.add("counts")
        elif path.endswith("/upstat"):
            profile.update({k: data[k] for k in ("archive", "likes") if k in data})
            found.add("upstat")
    profile["_sources"] = sources
    candidate.profile = profile
    return found


def archive_payload(row, mid):
    """Allowlist public archive metadata, preserving unknowns rather than inventing counts."""
    # Creator pages also list collaborations owned by another MID. Keep their
    # public response evidence, but do not attribute them to the displayed UP.
    bvid = row.get("bvid", "")
    if not re.fullmatch(r"BV[0-9A-Za-z]{10}", bvid):
        raise ValidationFailure("投稿列表缺少有效 BVID")
    return {
        k: row[k]
        for k in (
            "bvid",
            "aid",
            "mid",
            "title",
            "description",
            "pic",
            "created",
            "pubdate",
            "length",
            "duration",
            "typeid",
            "tid",
            "play",
            "comment",
            "video_review",
            "author",
            "is_union_video",
            "copyright",
            "season_id",
        )
        if k in row
    }


def inventory_video(row, mid, name, keyword, source):
    if integer(row.get("mid")) != mid:
        return None
    tid = integer(row.get("typeid", row.get("tid")))
    seconds = duration(row.get("length", row.get("duration")))
    published = timestamp(row.get("created", row.get("pubdate")))
    if tid not in GAME_TIDS or not seconds or seconds >= 600 or published is None:
        return None
    bvid = row["bvid"]
    if not str(row.get("title") or "").strip():
        return None
    return dict(
        id=bvid,
        creator_id=mid,
        aid=integer(row.get("aid")),
        title=row["title"],
        duration=seconds,
        published_at=published,
        views=integer(row.get("play")),
        comments=integer(row.get("comment")),
        danmaku=integer(row.get("video_review")),
        game=None,
        gaming_evidence=f"Creator chronological archive partition tid={tid}",
        url=f"https://www.bilibili.com/video/{bvid}",
        source=source,
        description=row.get("description"),
        thumbnail=row.get("pic"),
        metadata_extra={"discovery_keyword": keyword},
    )


def qualify(rows, mid, name, keyword, source, exhausted=False):
    """Filter a verified view-ranked prefix, then select ten owned gaming shorts."""
    distinct = {r["bvid"]: r for r in rows}
    rows = list(distinct.values())
    dates = [timestamp(r.get("created", r.get("pubdate"))) for r in rows]
    if any(d is None for d in dates):
        raise ValidationFailure("投稿列表缺少发布时间，无法核对视频元数据")
    rows.sort(key=lambda r: integer(r.get("play")) if integer(r.get("play")) is not None else -1,
              reverse=True)
    gaming = sum(integer(r.get("typeid", r.get("tid"))) in GAME_TIDS for r in rows)
    videos = [v for r in rows if (v := inventory_video(r, mid, name, keyword, source)) is not None]
    if any(v["views"] is None for v in videos):
        raise ValidationFailure("合格视频缺少播放量，无法核对播放排名")
    sufficient = len(rows) >= 30 or exhausted
    evidence = dict(
        inspected=len(rows),
        gaming=gaming,
        gaming_ratio=gaming / len(rows) if rows else None,
        eligible=len(videos),
        exhausted=exhausted,
        threshold=PRIMARY_RATIO,
        selection="top 10 eligible owned gaming shorts in verified descending-view prefix",
        order="click",
        videos_per_channel=PER_CHANNEL,
        checked_at=utcnow().isoformat(),
    )
    if sufficient and rows and gaming / len(rows) < PRIMARY_RATIO:
        return "rejected", [], evidence
    if sufficient and len(videos) >= PER_CHANNEL:
        selected = videos[:PER_CHANNEL]
        for rank, video in enumerate(selected, 1):
            video["metadata_extra"]["ranking"] = {
                "order": "click", "eligible_rank": rank, "views": video["views"],
                "source": source, "checked_at": evidence["checked_at"],
                "owner_mid": mid,
            }
        return "qualified", selected, evidence
    return ("rejected" if exhausted else "pending"), [], evidence


def mark_blocked(db, candidate, stage, error):
    candidate.status = "blocked"
    row = state(db, stage, str(candidate.id))
    row.status, row.error = "blocked", error
    if stage == "video_list":
        qualification = state(db, "qualification", str(candidate.id))
        qualification.status, qualification.error = "blocked", error
    db.commit()


async def qualify_channel(client, db, candidate, job, log, should_stop):
    scope = str(candidate.id)
    qualification = state(db, "qualification", scope)
    qualification.status, qualification.error = "running", None
    listing = state(db, "video_list", scope)
    listing.status, listing.error = "running", None
    db.commit()
    page = int(listing.checkpoint.get("page", 0)) + 1
    while True:
        if should_stop(db, job):
            return False
        packets, response = await client.channel(candidate.id, page)
        found = merge_profile(candidate, packets)
        account_state = state(db, "account_enrichment", scope)
        account_state.source = f"https://space.bilibili.com/{candidate.id}"
        prior = set(account_state.checkpoint.get("sources", []))
        account_state.checkpoint = {"sources": sorted(prior | found)}
        account_state.source = f"https://space.bilibili.com/{candidate.id}"
        account_state.status = "completed" if "profile" in prior | found else "pending"
        db.commit()  # Preserve successful profile responses even when archives are denied.
        if response.get("code") != 0 or response.get("status") != 200:
            error = f"UP 主 {candidate.id} 投稿列表不可访问（HTTP {response.get('status')}，code {response.get('code')}）；请正常人工登录后恢复"
            mark_blocked(db, candidate, "video_list", error)
            raise AccessRestricted(error)
        data = response["data"]
        vlist = (data.get("list") or {}).get("vlist")
        meta = data.get("page") or {}
        if not isinstance(vlist, list) or integer(meta.get("pn")) != page:
            raise AccessRestricted("投稿列表结构或页码校验失败；断点未推进")
        if response.get("params", {}).get("order") != "click":
            raise ValidationFailure("投稿列表不是播放量降序")
        payloads = [archive_payload(r, candidate.id) for r in vlist]
        prior_rows = db.scalars(select(Archive).where(Archive.creator_id == candidate.id)).all()
        prior_ids = {r.id for r in prior_rows}
        if page > 1 and vlist and all(r["bvid"] in prior_ids for r in payloads):
            raise AccessRestricted("投稿分页未前进；保留断点")
        eligible_page = [v for r in payloads if (v := inventory_video(
            r, candidate.id, candidate.name, candidate.keyword, candidate.source
        )) is not None]
        current_views = [v["views"] for v in eligible_page]
        if any(v is None for v in current_views):
            raise ValidationFailure("合格视频缺少播放量，无法核对排名")
        boundary = listing.checkpoint.get("last_eligible_views")
        moved = (current_views != sorted(current_views, reverse=True)
                 or (boundary is not None and current_views and max(current_views) > boundary))
        full_scan = listing.checkpoint.get("full_scan", False) or bool(moved)
        if moved and not listing.checkpoint.get("full_scan"):
            log(db, job, f"UP 主 {candidate.id} 合格视频播放排名存在漂移，改为完整可见投稿列表后排序", "WARN")
        source = f"https://space.bilibili.com/{candidate.id}/upload/video?order=click&page={page}"
        for r in payloads:
            if integer(r.get("mid")) != candidate.id:
                continue  # Collaboration remains in the raw page, not this owner's inventory.
            prior = db.get(Archive, r["bvid"])
            if prior is not None and prior.creator_id != candidate.id:
                raise ValidationFailure("跨频道重复视频标识；不能计入两个频道")
            upsert(
                db, Archive, [dict(id=r["bvid"], creator_id=candidate.id, payload=r, source=source)]
            )
        total, size = integer(meta.get("count")), integer(meta.get("ps"))
        if total is None or not size:
            raise ValidationFailure("投稿分页缺少总数或页大小")
        exhausted = page * size >= total or not vlist
        all_rows = [
            r.payload for r in db.scalars(select(Archive).where(Archive.creator_id == candidate.id))
        ]
        status, selected, evidence = qualify(
            all_rows, candidate.id, candidate.name, candidate.keyword, source, exhausted
        )
        evidence["full_visible_inventory"] = bool(exhausted)
        evidence["ranking_full_scan_required"] = full_scan
        if status == "qualified" and full_scan and not exhausted:
            status, selected = "pending", []
        candidate.evidence = evidence
        listing.checkpoint = {"page": page, "total": total, "size": size, "exhausted": exhausted,
                              "order": "click", "full_scan": full_scan,
                              "last_eligible_views": min(current_views) if current_views else boundary}
        listing.source = source
        listing.status = "completed" if status != "pending" else "running"
        qualification = state(db, "qualification", scope)
        qualification.checkpoint = evidence
        qualification.status = "completed" if status != "pending" else "pending"
        if status == "qualified":
            account = profile_record(candidate.id, candidate.profile, source)
            account["qualification"] = evidence
            if account_state.status == "completed":
                account["enriched_at"] = utcnow()
            upsert(db, Account, [account])
            for video in selected:
                upsert(db, Video, [video])
            candidate.status = "qualified"
        elif status == "rejected":
            candidate.status = "rejected"
        log(
            db,
            job,
            f"UP 主 {candidate.id}：已检查 {len(all_rows)} 条投稿；{status}，可用短视频 {evidence['eligible']}",
        )
        db.commit()
        if status != "pending":
            return True
        page += 1


async def enrich_channels(client, db, job, log, should_stop, mid=None):
    candidates = db.scalars(
        select(Candidate).where(
            Candidate.status.in_(["qualified", "selected"]),
            Candidate.id == mid if mid is not None else True,
        ).order_by(Candidate.collected_at)
    ).all()
    for candidate in candidates:
        account_row = db.get(Account, candidate.id)
        if account_row is None:
            raise ValidationFailure("合格频道缺少账号记录")
        if account_row.enriched_at is None:
            packets, response = await client.channel(candidate.id, 1)
            found = merge_profile(candidate, packets)
            profile_state = state(db, "account_enrichment", str(candidate.id))
            profile_state.source = f"https://space.bilibili.com/{candidate.id}"
            profile_state.checkpoint = {"sources": sorted(found)}
            if "profile" not in found:
                profile_state.status = "blocked"
                profile_state.error = "账号公开详情未成功返回；请正常登录检查"
                db.commit()
                raise AccessRestricted(profile_state.error)
            record = profile_record(candidate.id, candidate.profile, profile_state.source)
            record["enriched_at"] = utcnow()
            upsert(db, Account, [record])
            profile_state.status = "completed"
            db.commit()
        videos = db.scalars(
            select(Video)
            .where(Video.creator_id == candidate.id)
            .order_by(Video.published_at.desc())
        ).all()
        invalid = False
        for video in videos:
            if video.enriched_at is not None and "stat" in (video.metadata_extra or {}):
                continue
            if should_stop(db, job):
                return
            job.checkpoint = {
                "stage": "video_enrichment",
                "channel": str(candidate.id),
                "video": video.id,
            }
            progress = state(db, "video_enrichment", video.id)
            progress.status, progress.error = "running", None
            db.commit()
            try:
                await client.drain()
                client.responses = []  # Public batches already persisted; bound long-run memory.
                payload = await client.detail(video.id)
                detail_row = payload.get("videoData") or {}
                if (
                    integer(detail_row.get("tid")) not in GAME_TIDS
                    and integer(detail_row.get("tid_v2")) not in GAME_TIDS
                ):
                    raise ValidationFailure("详情页游戏分区校验失败")
                account, details = normalize_detail(payload, video)
                upsert(db, Account, [account])
                details["metadata_extra"] = {
                    **(video.metadata_extra or {}),
                    **details["metadata_extra"],
                }
                upsert(db, Video, [details])
                progress.status = "completed"
                progress.source = video.url
                progress.checkpoint = {"checked_at": utcnow().isoformat()}
                log(db, job, f"视频详情完成 {video.id}")
                db.commit()
                # Core upserts do not refresh ORM identities (sessions retain them
                # after commit). Text collection must see the new CID/part manifest.
                db.expire(video)
            except ValueError as exc:
                progress.status, progress.error = "rejected", str(exc)
                candidate.evidence = {
                    **candidate.evidence,
                    "rejection": str(exc),
                    "video_id": video.id,
                }
                candidate.status = "rejected"
                db.execute(delete(Video).where(Video.creator_id == candidate.id))
                db.execute(delete(Account).where(Account.id == candidate.id))
                log(db, job, f"UP 主 {candidate.id} 详情复核不合格，移出样本并等待替补", "WARN")
                db.commit()
                invalid = True
                break
        if not invalid:
            candidate.status = "selected"
            state(db, "validation", str(candidate.id)).status = "completed"
            db.commit()


async def pipeline(client, db, job, config, log, should_stop):
    """One diversity round of channel search, qualification and enrichment, then more rounds."""
    client.capture_danmaku = False  # Optional text acquisition starts after mandatory metadata.
    client.danmaku_packets = []
    if config.mode == "enrich":
        await enrich_channels(client, db, job, log, should_stop)
        return
    for page in range(1, config.pages_per_keyword + 1):
        for keyword in config.keywords:
            if should_stop(db, job):
                return
            discovery = state(db, "discovery", keyword)
            checkpoint = discovery.checkpoint
            if checkpoint.get("page", 0) >= page or checkpoint.get("exhausted"):
                continue
            discovery.status, discovery.error = "running", None
            db.commit()
            data, source = await client.search_channels(keyword, page)
            if integer(data.get("page")) != page:
                raise AccessRestricted("UP 主搜索页码不一致")
            rows = data.get("result") or []
            for row in rows:
                mid, name = integer(row.get("mid")), str(row.get("uname") or "").strip()
                if not mid or not name:
                    continue
                if db.get(Candidate, mid) is None:
                    profile = public_card(row)
                    db.add(
                        Candidate(
                            id=mid,
                            name=name,
                            keyword=keyword,
                            profile=profile,
                            source=source,
                            status="rejected"
                            if integer(row.get("videos")) is not None
                            and integer(row.get("videos")) < PER_CHANNEL
                            else "discovered",
                        )
                    )
            limit = integer(data.get("numPages"))
            discovery.checkpoint = {
                "page": page,
                "pages": limit,
                "exhausted": limit is not None and page >= limit,
            }
            discovery.status = "completed" if discovery.checkpoint["exhausted"] else "pending"
            discovery.source = source
            job.checkpoint = {"stage": "discovery", "keyword": keyword, "page": page}
            job.stats = {**job.stats, "seen": (job.stats or {}).get("seen", 0) + len(rows)}
            log(
                db,
                job,
                f"UP 主搜索 {keyword} 第 {page} 页：{len(rows)} 个账号；候选库存独立于研究样本",
            )
            db.commit()
        await enrich_channels(client, db, job, log, should_stop)
        # Interleave candidate strata in keyword order to avoid a single game's domination.
        queues = {
            k: db.scalars(
                select(Candidate)
                .where(Candidate.keyword == k, Candidate.status.in_(["discovered", "blocked"]))
                .order_by(Candidate.collected_at, Candidate.id)
            ).all()
            for k in config.keywords
        }
        while any(queues.values()):
            for keyword in config.keywords:
                if not queues[keyword]:
                    continue
                if db.scalar(select(func.count(Account.id))) >= TARGET_CHANNELS:
                    break
                candidate = queues[keyword].pop(0)
                job.checkpoint = {
                    "stage": "qualification",
                    "channel": str(candidate.id),
                    "keyword": keyword,
                }
                db.commit()
                if not await qualify_channel(client, db, candidate, job, log, should_stop):
                    return
            if db.scalar(select(func.count(Account.id))) >= TARGET_CHANNELS:
                break
        await enrich_channels(client, db, job, log, should_stop)
        if db.scalar(select(func.count(Account.id))) == TARGET_CHANNELS:
            return
    job.status = "paused"
    job.error = "已完成配置范围；样本尚未满足 500 × 10，请增加关键词或搜索页数后继续。"

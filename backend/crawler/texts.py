"""Optional text coverage from normal UI responses, with per-video durable checkpoints."""

import math
import re
import traceback

from playwright.async_api import Error as BrowserError
from playwright.async_api import TimeoutError as BrowserTimeout
from sqlalchemy import func, select
from sqlalchemy.exc import DataError

from backend.config import COMMENT_LIMIT
from backend.crawler.channels import state
from backend.crawler.client import AccessRestricted
from backend.crawler.danmaku import decode_segment
from backend.crawler.normalize import integer, timestamp
from backend.database.models import Comment, Danmaku, Video
from backend.database.repository import database_error_summary, upsert


def comment_records(data, bvid, aid, source):
    """Flatten nested previews and reply pages without confusing parent and root IDs."""
    result = {}

    def visit(row, fallback_root=None):
        if integer(row.get("oid")) != aid:
            return
        identity, content = (
            row.get("rpid_str") or row.get("rpid"),
            (row.get("content") or {}).get("message"),
        )
        if not identity or not isinstance(content, str) or not content.strip():
            return
        root = integer(row.get("root")) or fallback_root
        parent = integer(row.get("parent"))
        result[str(identity)] = dict(
            id=str(identity),
            video_id=bvid,
            parent_id=str(parent) if parent else None,
            root_id=str(root) if root else None,
            content=content,
            published_at=timestamp(row.get("ctime")),
            likes=integer(row.get("like")),
            reply_count=integer(row.get("rcount")),
            metadata_extra={
                k: row[k]
                for k in ("state", "type", "floor", "attr", "reply_control")
                if k in row
            },
            source=source,
        )
        for reply in row.get("replies") or []:
            visit(reply, root or integer(identity))

    for row in data.get("replies") or []:
        visit(row)
    for row in data.get("top_replies") or []:
        visit(row)
    if isinstance(data.get("top"), dict):
        for row in data["top"].values():
            if isinstance(row, dict):
                visit(row)
    return list(result.values())


async def collect_comments(client, db, video, job, should_stop):
    progress = state(db, "comments", video.id)
    if progress.status in ("completed", "skipped"):
        return
    progress.status, progress.error = "running", None
    db.commit()
    if video.aid is None:
        progress.status, progress.error = "blocked", "未获得 AID，无法核对评论所属视频"
        db.commit()
        return
    selected_ids = set(
        db.scalars(select(Comment.id).where(Comment.video_id == video.id))
    )
    if len(selected_ids) >= COMMENT_LIMIT:
        progress.status = "completed"
        progress.checkpoint = {
            **progress.checkpoint,
            "limit": COMMENT_LIMIT,
            "selected_count": len(selected_ids),
            "completion_reason": "limit_reached",
        }
        db.commit()
        return
    progress.checkpoint = {**progress.checkpoint, "ui_action": "comments.load"}
    db.commit()
    await client.load_comments()
    attempted = set()
    main_end = bool(progress.checkpoint.get("main_end"))
    roots = dict(progress.checkpoint.get("roots", {}))
    reply_pages = dict(progress.checkpoint.get("reply_pages", {}))
    main_cursor = dict(progress.checkpoint.get("main_cursor", {}))
    cursor = 0
    while True:
        if should_stop(db, job):
            return
        await client.drain()
        if (
            getattr(client, "capture_danmaku", False)
            and client.danmaku_packets
            and not client.dm_restricted
        ):
            # The normal player loads these while comments are being read. Save
            # them now, without additional requests or losing them on interruption.
            await collect_danmaku(
                client, db, video, job, should_stop, observed_only=True
            )
        packets = client.responses[cursor:]
        cursor = len(client.responses)
        relevant = [
            r
            for r in packets
            if r["path"].startswith("/x/v2/reply")
            and r["params"].get("oid") == str(video.aid)
        ]
        for r in relevant:
            if r["status"] == 200 and r["code"] == 12061:
                # The creator closed this video's comment section. This is a
                # local terminal outcome, not an authentication/rate-limit error.
                progress.status, progress.error = "skipped", None
                progress.checkpoint = {
                    **progress.checkpoint,
                    "completion_reason": "comments_closed",
                    "platform_code": 12061,
                    "limit": COMMENT_LIMIT,
                    "selected_count": len(selected_ids),
                }
                db.commit()
                return
            if r["code"] != 0 or r["status"] in (401, 403, 412, 429):
                progress.status, progress.error = (
                    "blocked",
                    f"评论访问受限 code {r['code']} HTTP {r['status']}",
                )
                db.commit()
                raise AccessRestricted(progress.error)
            data = r["data"] or {}
            if (
                r["path"].endswith("/main")
                or r["path"].endswith("/reply")
                and not r["params"].get("root")
            ):
                main_end = main_end or (data.get("cursor") or {}).get("is_end") is True
                main_cursor = {
                    k: v
                    for k, v in (data.get("cursor") or {}).items()
                    if k in {"is_begin", "is_end", "prev", "next", "mode", "all_count"}
                }
                if main_cursor.get("mode") not in (None, 3):
                    raise AccessRestricted("评论未采用平台默认热门排序；未继续采样")
            root = r["params"].get("root")
            page = data.get("page") or {}
            number, size, count = (
                integer(page.get(k)) for k in ("num", "size", "count")
            )
            if root and number and size and count is not None:
                previous = reply_pages.get(root, {})
                seen = set(previous.get("pages", [])) | {number}
                reply_pages[root] = {
                    "pages": sorted(seen),
                    "size": size,
                    "count": count,
                    "complete": set(range(1, max(1, math.ceil(count / size)) + 1))
                    <= seen,
                }
            rows = comment_records(data, video.id, video.aid, video.url)
            bounded = []
            for row in rows:
                if row["id"] in selected_ids:
                    bounded.append(row)
                elif len(selected_ids) < COMMENT_LIMIT:
                    selected_ids.add(row["id"])
                    bounded.append(row)
            rows = bounded
            upsert(db, Comment, rows)
            for row in rows:
                if not row["parent_id"]:
                    roots[row["id"]] = row["reply_count"]
        missing_roots = {}
        known_by_root = dict(
            db.execute(
                select(Comment.root_id, func.count(Comment.id))
                .where(Comment.video_id == video.id, Comment.root_id.is_not(None))
                .group_by(Comment.root_id)
            ).all()
        )
        for root, expected in roots.items():
            known = known_by_root.get(root, 0)
            if reply_pages.get(root, {}).get("complete"):
                continue  # Accessible page count can exclude deleted/hidden replies.
            if expected is None or known < expected:
                missing_roots[root] = expected - known if expected is not None else None
        progress.checkpoint = {
            **progress.checkpoint,
            "main_end": main_end,
            "roots": roots,
            "missing_replies": missing_roots,
            "unknown_reply_counts": [
                root for root, expected in roots.items() if expected is None
            ],
            "packets": progress.checkpoint.get("packets", 0) + len(relevant),
            "reply_pages": reply_pages,
            "main_cursor": main_cursor,
            "limit": COMMENT_LIMIT,
            "selected_count": len(selected_ids),
            "sorting": "platform_default_popular",
        }
        if len(selected_ids) >= COMMENT_LIMIT or (main_end and not missing_roots):
            progress.status = "completed"
            progress.checkpoint = {
                **progress.checkpoint,
                "completion_reason": (
                    "limit_reached"
                    if len(selected_ids) >= COMMENT_LIMIT
                    else "accessible_exhausted"
                ),
            }
            db.commit()
            return
        db.commit()
        for packet in relevant:
            packet["data"] = (
                None  # Parsed rows and pagination state are durable in PostgreSQL.
            )
        # Playwright locators pierce open shadow roots used by Bilibili comments.
        container = client.page.locator(
            "bili-comments, #comment, .comment-container"
        ).first
        controls = container.get_by_text(
            re.compile(r"^(展开更多回复|查看更多回复|下一页|点击查看)")
        )
        clicked = False
        # Pin the observed DOM nodes: nth locators from .all() can silently refer
        # to another control when a reply expansion replaces shadow-root content.
        handles = await controls.element_handles()
        try:
            for control in handles:
                if not await control.is_visible():
                    continue
                label = (await control.inner_text()).strip()
                identity = await control.evaluate("""e => {
                    let node = e;
                    while (node && node.tagName !== 'BILI-COMMENT-THREAD-RENDERER') {
                        node = node.parentElement || node.getRootNode()?.host;
                    }
                    return String(node?.data?.rpid_str || node?.data?.rpid || e.outerHTML.slice(0,160));
                }""")
                if reply_pages.get(identity, {}).get("complete"):
                    continue
                key = (
                    cursor,
                    label,
                    identity,
                )
                if key not in attempted and await control.is_visible():
                    await client.pace()
                    progress.checkpoint = {
                        **progress.checkpoint,
                        "ui_action": "comments.expand_reply",
                    }
                    db.commit()
                    try:
                        await control.click(timeout=5000)
                    except BrowserError as error:
                        if (
                            "not attached" in str(error).lower()
                            or "detached" in str(error).lower()
                        ):
                            continue  # Re-rendered node: observe fresh controls next pass.
                        raise
                    attempted.add(key)
                    await client.page.wait_for_timeout(1500)
                    clicked = True
                    break
        finally:
            for handle in handles:
                await handle.dispose()
        if not clicked:
            await client.pace()
            progress.checkpoint = {
                **progress.checkpoint,
                "ui_action": "comments.scroll",
            }
            db.commit()
            threads = container.locator("bili-comment-thread-renderer:visible")
            try:
                if await threads.count():
                    await threads.last.scroll_into_view_if_needed(timeout=5000)
                elif await container.is_visible():
                    await container.scroll_into_view_if_needed(timeout=5000)
            except BrowserTimeout:
                # Shadow DOM may re-render while Playwright waits for a stable
                # scroll target. A normal wheel action can still load the next
                # page; do not reload the whole video and lose that opportunity.
                progress.checkpoint = {
                    **progress.checkpoint,
                    "scroll_timeout_fallbacks": progress.checkpoint.get(
                        "scroll_timeout_fallbacks", 0
                    ) + 1,
                }
                db.commit()
            await client.page.mouse.wheel(0, 550)
            await client.page.wait_for_timeout(2000)
            await client.drain()
            if len(client.responses) == cursor:
                progress.status = "blocked"
                progress.error = (
                    "普通页面未提供更多评论或回复；可访问覆盖尚未证实完整，登录后恢复"
                )
                db.commit()
                return


def danmaku_parts(video):
    """Build the observable part manifest; never assume a multipart video has one CID."""
    metadata = video.metadata_extra or {}
    pages = metadata.get("pages") or []
    expected_parts = integer(metadata.get("videos"))
    if expected_parts and expected_parts > 1 and len(pages) != expected_parts:
        raise ValueError("分P列表不完整，无法证明全部弹幕 CID 已覆盖")
    if not pages:
        if video.cid is None:
            raise ValueError("未获得 CID，无法核对弹幕分段")
        return [dict(cid=video.cid, number=1, duration=video.duration, offset=0)]
    parts, seen = [], set()
    offset = 0
    for page in pages:
        cid, seconds, number = (
            integer(page.get("cid")),
            integer(page.get("duration")),
            integer(page.get("page")),
        )
        if not cid or not seconds or seconds >= 600 or not number or cid in seen:
            raise ValueError("分P清单含未知或重复的 CID、时长或页码")
        seen.add(cid)
        parts.append(dict(cid=cid, number=number, duration=seconds, offset=offset))
        offset += seconds
    if [part["number"] for part in parts] != list(
        range(1, len(parts) + 1)
    ) or offset != video.duration:
        raise ValueError("分P顺序或时长合计与视频详情不一致，未声明弹幕覆盖完整")
    return parts


async def collect_danmaku(client, db, video, job, should_stop, observed_only=False):
    progress = state(db, "danmaku", video.id)
    if progress.status == "completed":
        return
    try:
        parts = danmaku_parts(video)
    except ValueError as error:
        progress.status, progress.error = "blocked", str(error)
        db.commit()
        return
    checkpoints = dict(progress.checkpoint.get("parts", {}))
    progress.status, progress.error = "running", None
    db.commit()

    def save():
        checkpoint = {
            "parts": dict(checkpoints),
            "coverage": "all observed public player parts and segments; hidden/historical content unavailable",
        }
        if len(parts) == 1:
            checkpoint.update(checkpoints.get(str(parts[0]["cid"]), {}))
        progress.checkpoint = checkpoint
        db.commit()

    for part in parts:
        cid = str(part["cid"])
        expected = list(range(1, math.ceil(part["duration"] / 360) + 1))
        previous = checkpoints.get(cid, {})
        legacy = progress.checkpoint.get("segments", []) if part["number"] == 1 else []
        seen = set(previous.get("segments", legacy)).intersection(expected)
        checkpoints[cid] = {
            "segments": sorted(seen),
            "expected_segments": expected,
            "part": part["number"],
            "duration": part["duration"],
            "offset": part["offset"],
        }
        if set(expected) <= seen:
            save()
            continue
        if part["number"] > 1 and not observed_only:
            if should_stop(db, job):
                return
            await client.navigate(f"{video.url}?p={part['number']}")
        for segment in expected:
            if should_stop(db, job):
                return
            if segment in seen:
                continue
            if segment > 1 and not observed_only:
                player = client.page.locator("video").first
                if not await player.count():
                    break
                await client.pace()
                await player.evaluate(
                    "(v,t) => { v.currentTime = t; }",
                    min((segment - 1) * 360 + 0.1, part["duration"] - 0.1),
                )
            if not observed_only:
                await client.page.wait_for_timeout(5000)
            await client.drain()
            if getattr(client, "dm_restricted", None):
                progress.status = "blocked"
                progress.error = (
                    f"正常播放器弹幕访问受限 HTTP {client.dm_restricted}；已停止该操作"
                )
                save()
                raise AccessRestricted(progress.error)
            packets = [
                p
                for p in client.danmaku_packets
                if integer(p.get("oid")) == part["cid"]
            ]
            client.danmaku_packets = [
                p
                for p in client.danmaku_packets
                if integer(p.get("oid")) != part["cid"]
            ]
            for packet in packets:
                if integer(packet.get("oid")) != part["cid"]:
                    continue
                number = integer(packet.get("segment"))
                if number not in expected:
                    continue
                rows = []
                for record in decode_segment(packet["body"]):
                    if record["offset_seconds"] >= part["duration"]:
                        continue
                    original_offset = record["offset_seconds"]
                    rows.append(
                        {
                            **record,
                            "video_id": video.id,
                            "source": f"{video.url}?p={part['number']}",
                            "offset_seconds": part["offset"] + original_offset,
                            "metadata_extra": {
                                **(record.get("metadata_extra") or {}),
                                "cid": cid,
                                "part": part["number"],
                                "part_offset_seconds": original_offset,
                            },
                        }
                    )
                upsert(db, Danmaku, rows)
                seen.add(number)
            checkpoints[cid] = {
                "segments": sorted(seen),
                "expected_segments": expected,
                "part": part["number"],
                "duration": part["duration"],
                "offset": part["offset"],
            }
            save()
    complete = all(
        set(range(1, math.ceil(part["duration"] / 360) + 1))
        <= set(checkpoints.get(str(part["cid"]), {}).get("segments", []))
        for part in parts
    )
    progress.status = (
        "completed" if complete else "pending" if observed_only else "blocked"
    )
    progress.error = (
        None
        if complete or observed_only
        else "播放器未返回全部分P和弹幕分段，已保留断点；未请求受限替代接口"
    )
    save()


async def collect_text_video(client, db, video, job, name, should_stop, log):
    """Retry one browser timeout with durable data; never abandon the whole job."""
    video_id = video.id
    for attempt in range(2):
        if should_stop(db, job):
            return
        progress = state(db, name, video_id)
        progress.checkpoint = {**progress.checkpoint, "ui_action": f"{name}.open_video"}
        db.commit()
        try:
            await client.detail(video_id, force_browser=True)
            await (collect_danmaku if name == "danmaku" else collect_comments)(
                client, db, video, job, should_stop
            )
            return
        except BrowserTimeout as error:
            db.rollback()
            progress = state(db, name, video_id)
            # Only static operation names and source locations, never Playwright's
            # exception message (which may contain URLs, headers or page content).
            frames = [
                f
                for f in traceback.extract_tb(error.__traceback__)
                if "/backend/crawler/" in f.filename
            ]
            location = f"{frames[-1].name}:{frames[-1].lineno}" if frames else "browser"
            action = progress.checkpoint.get("ui_action", f"{name}.open_video")
            summary = f"TimeoutError：{action} ({location})；分页断点已保留"
            progress.status, progress.error = "failed", summary
            progress.checkpoint = {
                **progress.checkpoint,
                "timeout_count": progress.checkpoint.get("timeout_count", 0) + 1,
                "last_timeout_action": action,
                "last_timeout_location": location,
            }
            log(
                db,
                job,
                f"{name} {video_id}：{summary}；"
                + ("将按断点重试一次" if attempt == 0 else "继续其他视频"),
                "WARN",
            )
            if attempt == 1:
                job.stats = {**job.stats, "errors": job.stats.get("errors", 0) + 1}
            db.commit()
            await client.drain()
            client.responses, client.danmaku_packets, client.dm_restricted = (
                [],
                [],
                None,
            )
            if attempt == 0:
                await client.pace()


async def texts(client, db, job, config, should_stop, log):
    """Run full danmaku coverage before bounded popular-comment samples."""
    from backend.database.models import StageState

    videos = db.scalars(select(Video).order_by(Video.id)).all()
    enabled = [
        name
        for name, flag in (
            ("danmaku", config.collect_danmaku),
            ("comments", config.collect_comments),
        )
        if flag
    ]
    for name in enabled:
        client.capture_danmaku = name == "danmaku"
        processed = 0
        for video in videos:
            terminal = ("completed", "skipped") if name == "comments" else ("completed",)
            if state(db, name, video.id).status in terminal:
                continue
            db.commit()
            if should_stop(db, job):
                return
            if processed >= config.max_items:
                job.status, job.error = (
                    "paused",
                    "本次视频预算已用完；正文和分段断点保留，可继续恢复",
                )
                db.commit()
                return
            await client.drain()
            client.responses, client.danmaku_packets, client.dm_restricted = (
                [],
                [],
                None,
            )
            job.checkpoint = {"stage": name, "video": video.id}
            db.commit()
            video_id = video.id
            try:
                await collect_text_video(client, db, video, job, name, should_stop, log)
            except DataError as error:
                # Roll back only uncommitted records for this video, leaving earlier
                # segment checkpoints intact. Never retry bad data endlessly or stop
                # unrelated videos / the other text source because of one input row.
                db.rollback()
                progress = state(db, name, video_id)
                progress.status, progress.error = (
                    "failed",
                    database_error_summary(error),
                )
                job.stats = {**job.stats, "errors": job.stats.get("errors", 0) + 1}
                log(db, job, f"{name} {video_id}：{progress.error}", "ERROR")
                db.commit()
            except AccessRestricted as error:
                progress = state(db, name, video.id)
                progress.status, progress.error = "blocked", str(error)
                log(db, job, str(error), "WARN")
                db.commit()
                break  # Stop this affected source; do not retry it across other videos.
            if job.status != "running":
                return
            processed += 1
            progress = state(db, name, video.id)
            detail = (
                "；UP主已关闭评论区，跳过并继续其他视频"
                if progress.checkpoint.get("completion_reason") == "comments_closed"
                else ""
            )
            log(db, job, f"{name} {video.id}：{progress.status}，断点已保存{detail}")
            db.commit()
    complete = all(
        db.scalar(
            select(func.count())
            .select_from(StageState)
            .where(
                StageState.stage == name,
                StageState.status.in_(
                    ("completed", "skipped") if name == "comments" else ("completed",)
                ),
                StageState.scope.in_([v.id for v in videos]),
            )
        )
        == len(videos)
        for name in enabled
    )
    if job.status == "running" and not complete:
        job.status, job.error = (
            "paused",
            "文本阶段存在未完成或受限来源；元数据不受影响，正文和分页断点保留",
        )
        db.commit()

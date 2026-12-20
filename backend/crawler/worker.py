"""Independent durable PostgreSQL worker for channel-first collection."""

import argparse
import asyncio
import signal
import json
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from backend.config import ROOT
from backend.crawler.client import (
    HybridClient,
    AccessRestricted,
    manual_login,
    verify_saved_session,
    STATE_PATH,
)
from backend.crawler.channels import pipeline, state
from backend.crawler.normalize import ValidationFailure
from backend.crawler.texts import texts
from backend.analytics.progress import collection_progress
from backend.database.models import Job, JobLog, utcnow
from backend.database.repository import database_error_summary
from backend.database.session import SessionLocal, engine, init_db
from backend.schemas import JobConfig

SHUTDOWN = False


def log(db, job, message, level="INFO"):
    db.add(JobLog(job_id=job.id, level=level, message=message))
    with (ROOT / "logs/crawler.log").open("a") as f:
        f.write(f"{utcnow().isoformat()} {job.id} {level} {message}\n")


def should_stop(db, job):
    db.refresh(job)
    if SHUTDOWN or job.stop_requested:
        job.status = "paused"
        db.commit()
        return True
    job.heartbeat_at = utcnow()
    db.commit()
    return False


async def process(job_id):
    with SessionLocal() as db:
        job = db.scalar(select(Job).where(Job.id == job_id).with_for_update())
        if job is None or job.status not in ("queued", "running"):
            return
        config = JobConfig.model_validate(job.config)
        job.status, job.error, job.heartbeat_at = "running", None, utcnow()
        log(
            db,
            job,
            "频道优先采集：候选库存 → 投稿列表 → 资格验证 → 每人播放最高10条 → 详情补全",
        )
        db.commit()
        collection_started = False
        try:
            if should_stop(db, job):
                return
            if config.mode == "texts" and not collection_progress(db)["targets_met"]:
                raise AccessRestricted(
                    "可选文本任务等待 500 个合格账号各 10 条视频及必要详情补全完成"
                )
            async with HybridClient(config.interval, config.headless) as client:
                if STATE_PATH.exists():
                    await client.verify_session()
                    log(
                        db,
                        job,
                        "保存的认证会话已由平台确认有效；使用该浏览器上下文继续采集",
                    )
                    db.commit()
                log(
                    db, job, f"HTTPX 探测可用={client.http_available}；正常浏览器已就绪"
                )
                db.commit()
                collection_started = True
                if config.mode == "texts":
                    await texts(client, db, job, config, should_stop, log)
                else:
                    await pipeline(client, db, job, config, log, should_stop)
                    if (
                        job.status == "running"
                        and collection_progress(db)["targets_met"]
                        and (config.collect_comments or config.collect_danmaku)
                    ):
                        await texts(client, db, job, config, should_stop, log)
                if job.status == "running":
                    job.status = "completed"
                progress = collection_progress(db)
                job.stats = {
                    **job.stats,
                    **{
                        k: progress[k]
                        for k in (
                            "candidates",
                            "qualified_channels",
                            "channels_with_10",
                            "valid_videos",
                            "enriched_videos",
                            "comments",
                            "replies",
                            "danmaku",
                        )
                    },
                }
                log(
                    db,
                    job,
                    f"任务{job.status}；资格通过 {progress['qualified_channels']}/500，合格视频 {progress['valid_videos']}/5000；达标={progress['targets_met']}",
                )
                db.commit()
                if job.status == "completed" and progress["targets_met"]:
                    from backend.utils.snapshot import audit

                    report = audit(db)
                    validation = state(db, "validation", "dataset")
                    failed = (
                        report["comment_limit_violations"]
                        or report["detail_owner_mismatches"]
                        or report["detail_owner_evidence_missing"]
                        or report["invalid_duration"]
                    )
                    validation.status = "failed" if failed else "completed"
                    validation.checkpoint = {
                        "counts": report["counts"],
                        "ranked_channels": progress["ranked_channels"],
                        "comment_limit_violations": report["comment_limit_violations"],
                        "detail_owner_mismatches": report["detail_owner_mismatches"],
                        "detail_owner_evidence_missing": report[
                            "detail_owner_evidence_missing"
                        ],
                    }
                    job.checkpoint = {"stage": "validation", "channel": "dataset"}
                    db.commit()
                    if failed:
                        raise ValidationFailure(
                            "最终数据审计未通过；请检查数据集质量断点"
                        )
                    destination = ROOT / "data/processed/collection-audit.json"
                    temporary = destination.with_suffix(".tmp")
                    temporary.write_text(
                        json.dumps(report, ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )
                    temporary.replace(destination)
                    log(
                        db,
                        job,
                        "最终数据审计通过：500频道×10条、播放排名、归属与评论上限已核对",
                    )
                    db.commit()
        except Exception as exc:
            db.rollback()
            job = db.get(Job, job_id)
            job.status = "blocked" if isinstance(exc, AccessRestricted) else "failed"
            job.error = (
                str(exc)
                if isinstance(exc, (AccessRestricted, ValidationFailure))
                else database_error_summary(exc)
                if isinstance(exc, SQLAlchemyError)
                else f"{type(exc).__name__}：采集失败，已提交的分阶段断点保留"
            )
            checkpoint = job.checkpoint or {}
            stage = checkpoint.get("stage")
            scope = (
                checkpoint.get("video")
                or checkpoint.get("channel")
                or checkpoint.get("keyword")
            )
            if collection_started and stage and scope:
                failure = state(db, stage, str(scope))
                failure.status, failure.error = job.status, job.error
            job.stats = {**job.stats, "errors": job.stats.get("errors", 0) + 1}
            log(db, job, job.error, "WARN" if job.status == "blocked" else "ERROR")
            db.commit()


async def run(once=False):
    init_db()
    # Session-level lock lives on this dedicated connection, outside ORM pool transactions.
    with engine.connect() as lock:
        if not lock.scalar(text("SELECT pg_try_advisory_lock(604192702)")):
            raise SystemExit("已有采集进程运行，请勿重复启动")
        lock.commit()
        try:
            with SessionLocal() as db:
                for job in db.scalars(select(Job).where(Job.status == "running")).all():
                    job.status = "paused"
                    job.error = "上次进程意外退出；可从已提交断点恢复"
                db.commit()
            while not SHUTDOWN:
                with SessionLocal() as db:
                    job = db.scalar(
                        select(Job)
                        .where(Job.status == "queued")
                        .order_by(Job.created_at)
                        .with_for_update(skip_locked=True)
                        .limit(1)
                    )
                    job_id = job.id if job else None
                    if job is not None:
                        job.status = "running"
                        job.heartbeat_at = utcnow()
                        db.commit()
                if job_id:
                    await process(job_id)
                if once:
                    break
                await asyncio.sleep(2)
        finally:
            try:
                lock.execute(text("SELECT pg_advisory_unlock(604192702)"))
                lock.commit()
            except SQLAlchemyError:
                # A server restart already released this connection's lock.
                pass


def main():
    parser = argparse.ArgumentParser(description="GameScope 独立采集进程")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--login", action="store_true")
    parser.add_argument("--verify-login", action="store_true")
    args = parser.parse_args()

    def stop(*_):
        global SHUTDOWN
        SHUTDOWN = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        asyncio.run(
            manual_login()
            if args.login
            else verify_saved_session()
            if args.verify_login
            else run(args.once)
        )
    except AccessRestricted as error:
        raise SystemExit(str(error))
    except SQLAlchemyError:
        raise SystemExit(
            "PostgreSQL 连接中断；已提交断点保留。数据库恢复后请重启 worker 并恢复任务。"
        )


if __name__ == "__main__":
    main()

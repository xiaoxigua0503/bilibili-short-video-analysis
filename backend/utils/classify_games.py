"""Audit all game labels; apply explicitly with --apply. Preserve each audit run."""

import argparse
import csv
import io
import json
import re
from collections import Counter
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select

from backend.analytics.game_context import (
    VERSION as CONTEXT_VERSION,
)
from backend.analytics.game_context import (
    context_matches,
    fingerprint,
    load_reviews,
    resolve_context,
)
from backend.analytics.games import VERSION, classify_game
from backend.config import ROOT
from backend.database.models import Account, Comment, Danmaku, Video, utcnow
from backend.database.session import SessionLocal


def reclassify(db, apply=False, context=False):
    rows = db.scalars(select(Video).order_by(Video.id)).all()
    strict = {row.id: classify_game(row.title, row.tags) for row in rows}
    peers = {}
    for row in rows:
        if strict[row.id]["game"]:
            peers.setdefault(row.creator_id, Counter())[strict[row.id]["game"]] += 1
    accounts = {a.id: a for a in db.scalars(select(Account))} if context else {}
    reviews = load_reviews() if context else {}
    audit = []
    for row in rows:
        classification = strict[row.id]
        prior = (row.metadata_extra or {}).get("game_classification", {})
        if classification["game"] is None:
            if context:
                audience = Counter()
                for model, limit in [(Comment, 25), (Danmaku, 40)]:
                    query = select(model.content).where(model.video_id == row.id)
                    query = (
                        query.order_by(Comment.likes.desc().nullslast(), Comment.id)
                        if model == Comment
                        else query.order_by(Danmaku.offset_seconds, Danmaku.id)
                    )
                    for content in db.scalars(query.limit(limit)):
                        # Platform emoji names are not audience discussion of a game.
                        audience.update(
                            context_matches(re.sub(r"\[[^\]]*\]", "", content)).keys()
                        )
                review = reviews.get(row.id)
                if review and review["input_fingerprint"] != fingerprint(row):
                    review = None
                classification = resolve_context(
                    row,
                    classification,
                    accounts.get(row.creator_id),
                    peers.get(row.creator_id, {}),
                    audience,
                    review,
                )
            elif prior.get("version") == CONTEXT_VERSION and prior.get(
                "input_fingerprint"
            ) == fingerprint(row):
                classification = dict(prior)
        if classification["status"] == "identified":
            classification["confidence"] = "high"
        original = prior.get("original_game", row.game)
        audit.append(
            {
                "id": row.id,
                "title": row.title,
                "url": row.url,
                "previous_game": row.game,
                "original_game": original,
                **classification,
            }
        )
        if apply:
            classification["original_game"] = original
            row.metadata_extra = {
                **(row.metadata_extra or {}),
                "game_classification": classification,
            }
            row.game = classification["game"]
    report = {
        "version": CONTEXT_VERSION
        if any(r["version"] == CONTEXT_VERSION for r in audit)
        else VERSION,
        "generated_at": utcnow().isoformat(),
        "applied": apply,
        "videos": len(rows),
        "before_missing": sum(r["previous_game"] is None for r in audit),
        "after_missing": sum(r["game"] is None for r in audit),
        "recovered": sum(
            r["previous_game"] is None and r["game"] is not None for r in audit
        ),
        "changed": sum(r["previous_game"] != r["game"] for r in audit),
        "statuses": dict(Counter(r["status"] for r in audit)),
        "confidence": dict(Counter(r.get("confidence", "unresolved") for r in audit)),
        "games": dict(Counter(r["game"] for r in audit if r["game"])),
        "records": audit,
    }
    if apply:
        db.flush()
    return report


def review_csv(report):
    """Always regenerate the review queue from the same committed classification."""
    output = io.StringIO(newline="")
    fields = [
        "id",
        "title",
        "original_game",
        "previous_game",
        "game",
        "status",
        "reason",
        "basis",
        "candidates",
        "evidence",
        "url",
    ]
    writer = csv.DictWriter(output, fieldnames=fields)
    writer.writeheader()
    for row in report["records"]:
        if row["game"] is not None:
            continue
        safe = {}
        for key in fields:
            value = row.get(key)
            value = (
                json.dumps(value, ensure_ascii=False)
                if isinstance(value, (list, dict))
                else ""
                if value is None
                else str(value)
            )
            safe[key] = (
                "'" + value
                if value.lstrip().startswith(("=", "+", "-", "@"))
                else value
            )
        writer.writerow(safe)
    return output.getvalue()


def contextual_csv(report):
    """Keep every approximate decision inspectable even after the NULL queue clears."""
    output = io.StringIO(newline="")
    fields = [
        "id",
        "title",
        "previous_game",
        "game",
        "status",
        "confidence",
        "strict_status",
        "reason",
        "candidates",
        "evidence",
        "url",
    ]
    writer = csv.DictWriter(output, fieldnames=fields)
    writer.writeheader()
    for row in report["records"]:
        if row["version"] != CONTEXT_VERSION:
            continue
        safe = {}
        for field in fields:
            value = row.get(field)
            value = (
                json.dumps(value, ensure_ascii=False)
                if isinstance(value, (dict, list))
                else str(value)
                if value is not None
                else ""
            )
            safe[field] = (
                "'" + value
                if value.lstrip().startswith(("=", "+", "-", "@"))
                else value
            )
        writer.writerow(safe)
    return output.getvalue()


def atomic_write(path, content, encoding="utf-8"):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        temporary.write_text(content, encoding=encoding)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def save_report(report, root=ROOT):
    root = Path(root)
    payload = json.dumps(report, ensure_ascii=False, indent=2)
    name = (
        "game-classification-audit.json"
        if report["applied"]
        else "game-classification-preview.json"
    )
    current = root / "data/processed" / name
    # Archive the prior applied report before publishing a new revision.
    if report["applied"] and current.exists():
        prior = json.loads(current.read_text(encoding="utf-8"))
        stamp = prior["generated_at"].replace(":", "")
        atomic_write(
            root
            / "data/processed/game-classification-history"
            / f"{prior['version']}-{stamp}.json",
            json.dumps(prior, ensure_ascii=False, indent=2),
        )
    atomic_write(current, payload)
    if report["applied"]:
        atomic_write(
            root / "data/exports/game-classification-review.csv",
            review_csv(report),
            encoding="utf-8-sig",
        )
        atomic_write(
            root / "data/exports/game-classification-resolved.csv",
            contextual_csv(report),
            encoding="utf-8-sig",
        )


def main():
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument(
        "--context",
        action="store_true",
        help="Use reviewed context, descriptions, creator history and sampled audience text",
    )
    args = parser.parse_args()
    with SessionLocal() as db:
        report = reclassify(db, args.apply, context=args.context)
        if args.apply:
            db.commit()
        save_report(report)
        print(
            json.dumps(
                {k: v for k, v in report.items() if k not in {"records", "games"}},
                ensure_ascii=False,
                indent=2,
            )
        )


if __name__ == "__main__":
    main()

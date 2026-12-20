"""Approximate primary-game resolution with explicit, inspectable evidence.

Strict title/tag identification remains separate. Creator history is a prior,
never a new training label: only strict identifications enter that history.
Scores rank candidates; confidence labels are heuristic, not probabilities.
"""

import hashlib
import json
import re
from collections import Counter
from pathlib import Path

from backend.analytics.games import matches, normalized

VERSION = "2026-12-08.3-context"
SCOPE_LABELS = {"多游戏综合", "游戏行业与工具", "非游戏内容"}
EXTRA_ALIASES = {
    "传奇": ["传奇手游", "传奇游戏", "传奇打金", "传奇搬砖"],
    "无限暖暖": ["无限暖暖"],
    "闪耀暖暖": ["闪耀暖暖"],
    "三角符文": ["三角符文", "Deltarune"],
    "深岩银河": ["深岩银河"],
    "饼干点点乐": ["cookie clicker", "饼干点点乐"],
    "黄老饼梦游惊奇": ["黄老饼梦游惊奇"],
    "星座上升": ["星座上升"],
    "猫次郎": ["猫次郎"],
    "鬼谷八荒": ["鬼谷八荒"],
    "太吾绘卷": ["太吾绘卷"],
    "无尽冬日": ["无尽冬日"],
    "幽灵线东京": ["幽灵线东京"],
    "机械迷城2": ["机械迷城2", "Machinarium 2"],
    "黑客帝国觉醒": ["黑客帝国觉醒"],
    "Telling Lies": ["Telling Lies"],
    "外星人模拟器": ["外星人模拟器"],
    "校花的贴身高手": ["校花的贴身高手", "校花の贴身高手"],
    "Holstin": ["Holstin"],
    "Crimson Capes": ["Crimson Capes"],
    "Mekkablood: Quarry Assault": ["Mekkablood"],
    "Kitsune: The Journey of Adashino": ["Kitsune: The Journey of Adashino"],
    "帕特里克的无穷箱子奇遇": ["帕特里克的无穷箱子奇遇", "Patrick's Parabox"],
    "救命我放错技能了": ["救命我放错技能了", "Help, I Cast the Wrong Spell"],
    "方境战记": ["方境战记", "Block Fight"],
    "亨布莱特": ["亨布莱特", "Humblets"],
    "噢我的AI": ["噢我的AI", "Omi Oh My AI"],
    "元气健身": ["元气健身"],
    "及时抵达": ["及时抵达", "arrive-in-time"],
    "绯色修仙录": ["绯色修仙录"],
    "社群审查": ["社群审查"],
    "幸福岛": ["幸福岛"],
    "我叫MT": ["我叫MT"],
    "舞萌": ["maimai", "舞萌"],
    "守望先锋": ["锤妹", "小锤"],
    "黑神话悟空": ["黑猴"],
    "明末渊虚之羽": ["明末"],
    "影之刃零": ["影之刃零"],
}


def context_matches(text):
    found = dict(matches(text))
    compact = normalized(text)
    for game, aliases in EXTRA_ALIASES.items():
        for alias in aliases:
            if normalized(alias) in compact:
                found[game] = alias
                break
    # The creator handle prefixes are explicit games, unlike generic OW words.
    if re.search(r"^(?:ow|OW)|(?:OW|ow)$", text or ""):
        found["守望先锋"] = "OW"
    return found


def fingerprint(video):
    published = getattr(video, "published_at", None)
    payload = [
        video.title,
        video.tags,
        video.description,
        video.creator_id,
        published.isoformat() if published else None,
        getattr(video, "thumbnail", None),
    ]
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()


def load_reviews():
    path = Path(__file__).with_name("game_context_reviews.json")
    return json.loads(path.read_text()) if path.exists() else {}


def resolve_context(video, strict, account, peers, audience=None, review=None):
    """Resolve only a strict classifier's unresolved rows; retain all alternatives."""
    evidence = list(strict["evidence"])
    scores = Counter()
    source_games = {}

    def add(source, text, weight):
        hits = context_matches(text or "")
        source_games.setdefault(source, set()).update(hits)
        for game, alias in hits.items():
            scores[game] += weight
            evidence.append(
                {
                    "source": source,
                    "game": game,
                    "alias": alias,
                    "text": alias
                    if source in {"description", "creator_profile"}
                    else (text or "")[:200],
                }
            )

    for item in strict["evidence"]:
        scores[item["game"]] += {"title": 7, "tag": 4, "campaign_tag": 1.5}.get(
            item["source"], 0
        )
        source_games.setdefault(item["source"], set()).add(item["game"])
    # Extra names are applied here, so the conservative baseline is reproducible.
    extra_title = set(context_matches(video.title)) - set(matches(video.title))
    for game in extra_title:
        scores[game] += 7
        source_games.setdefault("title", set()).add(game)
        evidence.append({"source": "title", "game": game, "text": video.title})
    for tag in video.tags or []:
        if not isinstance(tag, str) or tag.lstrip().startswith("发现《"):
            continue
        for game in set(context_matches(tag)) - set(matches(tag)):
            scores[game] += 4
            source_games.setdefault("tag", set()).add(game)
            evidence.append({"source": "tag", "game": game, "text": tag})
    # Ignore the author's recurring donation/shop promotion after the main text.
    description = re.split(
        r"想要支持UP主|商务合作|商业合作|支持一下小店",
        video.description or "",
        flags=re.IGNORECASE,
    )[0]
    add("description", description, 5)
    if account:
        add("creator_name", account.name, 3)
        add("creator_profile", account.description, 2)
        for tag in account.tags or []:
            if isinstance(tag, str):
                add("creator_tag", tag, 2)
    total = sum(peers.values())
    if total:
        for game, count in peers.items():
            weight = 6 * count / total * min(total / 4, 1)
            scores[game] += weight
            evidence.append(
                {
                    "source": "creator_strict_history",
                    "game": game,
                    "videos": count,
                    "total": total,
                    "weight": round(weight, 3),
                }
            )
    for game, count in (audience or {}).items():
        scores[game] += min(count, 3) * 0.5
        evidence.append(
            {"source": "audience_mentions", "game": game, "mentions": count}
        )

    ordered = sorted(scores, key=lambda g: (-scores[g], g))
    result = {
        **strict,
        "version": VERSION,
        "strict_status": strict["status"],
        "status": "inferred",
        "basis": "context",
        "reason": "weighted_public_evidence",
        "confidence": "low",
        "evidence": evidence,
        "candidates": list(dict.fromkeys([*strict["candidates"], *ordered])),
        "scores": {g: round(scores[g], 3) for g in ordered},
        "input_fingerprint": fingerprint(video),
    }
    if review:
        if review["input_fingerprint"] != fingerprint(video):
            raise ValueError(f"Stale contextual review: {video.id}")
        result.update(
            game=review["game"],
            confidence=review["confidence"],
            reason="reviewed_public_context",
        )
        result["evidence"].append(
            {"source": "context_review", "text": review["reason"]}
        )
    else:
        # Adjacent editions are routinely co-tagged. Publication date plus the
        # CS2 tag distinguishes the newer game without trusting creator majority.
        direct = source_games.get("title", set()) | source_games.get("tag", set())
        if {"CS2", "CSGO"} <= direct <= {"CS2", "CSGO", "赛马娘"}:
            current = (
                video.published_at
                and video.published_at.date().isoformat() >= "2023-09-28"
            )
            game = "CS2" if current else "CSGO"
            result.update(
                game=game, confidence="medium", reason="counter_strike_edition_context"
            )
        elif ordered:
            first = ordered[0]
            gap = scores[first] - (scores[ordered[1]] if len(ordered) > 1 else 0)
            local = set().union(
                *(
                    source_games.get(s, set())
                    for s in ["title", "tag", "description", "campaign_tag"]
                )
            )
            supported = first in local
            confidence = (
                "high"
                if supported and scores[first] >= 12 and gap >= 6
                else "medium"
                if supported and gap >= 3
                else "low"
            )
            result.update(game=first, confidence=confidence)
        else:
            result.update(
                game=None, status="insufficient", reason="no_context_evidence"
            )
    if result["game"] in SCOPE_LABELS:
        result["status"] = (
            "multi_game" if result["game"] == "多游戏综合" else "non_game"
        )
    return result

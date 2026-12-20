"""Versioned, atomic local term index for the frozen research corpus.

Raw text remains in PostgreSQL. SQLite contains only per-video word counts,
so repeated filters never need to tokenize the whole corpus again.
"""

from collections import Counter
from contextlib import closing
import json
import re
import sqlite3
from pathlib import Path

import jieba
from sqlalchemy import func, select

from backend.config import ROOT
from backend.database.models import Comment, Danmaku

INDEX_PATH = ROOT / "data/processed/text-analysis.sqlite3"
VERSION = 1
STOPWORDS = set("的 了 是 我 你 他 她 它 在 和 也 都 就 很 有 这 那 不 还 啊 吧 呢 一个 这个 那个 我们 你们 他们 可以 什么 怎么 真的 哈哈 哈哈哈 不是 就是 没有 还是 但是 所以 因为 觉得 时候 现在 知道 自己 这样 那样 这种 那种 只是 已经 然后 一下 一点 一直 其实 可能 应该 不会 不能 不要 不了 还有 这么 那么 看到 感觉 确实 啥 啥的 b站 B站 bilibili www http https com".split())
WORD = re.compile(r"[\u4e00-\u9fffA-Za-z]")


def tokens(content):
    for value in jieba.cut(content):
        value = value.strip().lower()
        if 1 < len(value) <= 32 and WORD.search(value) and value not in STOPWORDS:
            yield value


def fingerprint(db):
    return {
        kind: [int(n), stamp.isoformat() if stamp else None]
        for kind, model in (("comments", Comment), ("danmaku", Danmaku))
        for n, stamp in [db.execute(select(func.count(model.id), func.max(model.collected_at))).one()]
    }


def build_index(db, destination=INDEX_PATH):
    """One consistent source snapshot; publish only after every row is indexed."""
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(".tmp")
    temporary.unlink(missing_ok=True)
    revision = fingerprint(db)
    try:
        with closing(sqlite3.connect(temporary)) as index:
            index.executescript("""
                CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE terms (kind TEXT, video_id TEXT, word TEXT, n INTEGER NOT NULL,
                    PRIMARY KEY (kind, video_id, word)) WITHOUT ROWID;
                CREATE TABLE documents (kind TEXT, video_id TEXT, n INTEGER NOT NULL,
                    PRIMARY KEY (kind, video_id)) WITHOUT ROWID;
            """)
            for kind, model in (("comments", Comment), ("danmaku", Danmaku)):
                current, counts, documents, total = None, Counter(), 0, 0

                def save():
                    if current is None:
                        return
                    index.executemany("INSERT INTO terms VALUES (?,?,?,?)", ((kind, current, w, int(n)) for w, n in counts.items()))
                    index.execute("INSERT INTO documents VALUES (?,?,?)", (kind, current, documents))

                for video_id, content in db.execute(select(model.video_id, model.content).order_by(model.video_id, model.id).execution_options(yield_per=2000)):
                    if current is not None and current != video_id:
                        save()
                        counts.clear()
                        documents = 0
                    current = video_id
                    counts.update(tokens(content))
                    documents += 1
                    total += 1
                save()
                print(f"Indexed {kind}: {total:,} records", flush=True)
            index.execute("INSERT INTO meta VALUES ('revision',?)", (json.dumps(revision, sort_keys=True),))
            index.execute("INSERT INTO meta VALUES ('version',?)", (str(VERSION),))
            index.commit()
            index.execute("ANALYZE")
        temporary.replace(destination)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    return revision


def summary(db, video_ids, sources, path=INDEX_PATH):
    """Aggregate exactly the selected videos; tests and stale indexes use raw rows."""
    counts = {kind: 0 for kind in sources}
    frequency = Counter()
    if not video_ids:
        return counts, frequency, False
    isolated = bool(db.get_bind().get_execution_options().get("schema_translate_map"))
    if (not isolated or Path(path) != INDEX_PATH) and Path(path).exists():
        with closing(sqlite3.connect(f"{Path(path).as_uri()}?mode=ro", uri=True)) as index:
            metadata = dict(index.execute("SELECT key,value FROM meta"))
            if metadata.get("version") == str(VERSION) and json.loads(metadata["revision"]) == fingerprint(db):
                # Temporary scope avoids parameter-count limits for large selections.
                index.execute("CREATE TEMP TABLE scope (id TEXT PRIMARY KEY)")
                index.executemany("INSERT OR IGNORE INTO scope VALUES (?)", ((v,) for v in video_ids))
                placeholders = ",".join("?" for _ in sources)
                for kind, n in index.execute(f"SELECT kind,SUM(n) FROM documents JOIN scope ON video_id=scope.id WHERE kind IN ({placeholders}) GROUP BY kind", sources):
                    counts[kind] = int(n)
                frequency.update(dict(index.execute(f"SELECT word,SUM(n) FROM terms JOIN scope ON video_id=scope.id WHERE kind IN ({placeholders}) GROUP BY word", sources)))
                return counts, frequency, True
    for kind, model in (("comments", Comment), ("danmaku", Danmaku)):
        if kind not in sources:
            continue
        for content in db.scalars(select(model.content).where(model.video_id.in_(video_ids)).execution_options(yield_per=2000)):
            counts[kind] += 1
            frequency.update(tokens(content))
    return counts, frequency, False

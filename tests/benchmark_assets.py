"""Optional 100k-row performance probe in an isolated, automatically dropped schema."""

import json
import uuid

from sqlalchemy import text

from backend.database.models import Base
from backend.database.session import engine


def main():
    schema = "bench_gamescope_" + uuid.uuid4().hex
    results = {}
    with engine.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {schema}"))
    try:
        scoped = engine.execution_options(schema_translate_map={None: schema})
        Base.metadata.create_all(scoped)
        with engine.begin() as conn:
            conn.execute(text(f"SET LOCAL search_path TO {schema},public"))
            conn.execute(
                text(
                    "INSERT INTO accounts(id,name,source,collected_at) VALUES (900001,'TEST_ONLY_PERF','benchmark',now())"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO videos(id,creator_id,title,duration,gaming_evidence,url,source,collected_at) SELECT 'BVPERF'||lpad(g::text,6,'0'),900001,'TEST_ONLY_PERF',60,'test','https://example.invalid','benchmark',now() FROM generate_series(0,999) g"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO comments(id,video_id,content,likes,source,collected_at,published_at) SELECT g::text,'BVPERF'||lpad((g%1000)::text,6,'0'),CASE WHEN g%10=0 THEN 'TEST_ONLY boss fight' ELSE 'TEST_ONLY gaming' END,g%500,'benchmark',now()-g*interval '1 second',now()-g*interval '1 second' FROM generate_series(1,100000) g"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO danmaku(id,video_id,content,offset_seconds,source,collected_at,published_at) SELECT g::text,'BVPERF'||lpad((g%1000)::text,6,'0'),'TEST_ONLY gaming',g%599,'benchmark',now()-g*interval '1 second',now()-g*interval '1 second' FROM generate_series(1,100000) g"
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX bench_comments_text ON comments USING gin(content gin_trgm_ops)"
                )
            )
            conn.execute(text("ANALYZE comments"))
            conn.execute(text("ANALYZE danmaku"))
            probes = {
                "comment_newest_page": "SELECT id FROM comments ORDER BY collected_at DESC,id LIMIT 20",
                "comment_search_count": "SELECT count(*) FROM comments WHERE content ILIKE '%boss%'",
                "comment_video_filter": "SELECT id FROM comments WHERE video_id='BVPERF000001' ORDER BY likes DESC NULLS LAST,id LIMIT 20",
                "danmaku_timeline": "SELECT floor(offset_seconds/10)*10,count(*) FROM danmaku GROUP BY 1 ORDER BY 1",
                "danmaku_video_playback": "SELECT id FROM danmaku WHERE video_id='BVPERF000001' AND offset_seconds BETWEEN 10 AND 200 ORDER BY offset_seconds LIMIT 20",
                "danmaku_deep_page": "SELECT id FROM danmaku ORDER BY collected_at DESC,id OFFSET 90000 LIMIT 20",
            }
            for name, sql in probes.items():
                plan = conn.execute(
                    text("EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) " + sql)
                ).scalar()[0]
                results[name] = {
                    "execution_ms": plan["Execution Time"],
                    "plan": plan["Plan"]["Node Type"],
                    "shared_hit_blocks": plan["Plan"].get("Shared Hit Blocks"),
                }
        print(
            json.dumps(
                {
                    "fixture_only": True,
                    "rows_per_text_table": 100000,
                    "results": results,
                },
                indent=2,
            )
        )
    finally:
        with engine.begin() as conn:
            conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))


if __name__ == "__main__":
    main()

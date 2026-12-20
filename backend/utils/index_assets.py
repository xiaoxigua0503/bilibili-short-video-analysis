"""Online text-asset indexes. No dataset changes or exclusive table locks."""

from sqlalchemy import text
from sqlalchemy.schema import CreateIndex

from backend.database.models import Comment, Danmaku
from backend.database.session import engine


def main():
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.execute(text("SET lock_timeout='2s'"))
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
        for model in (Comment, Danmaku):
            for index in sorted(model.__table__.indexes, key=lambda i: i.name):
                statement = str(
                    CreateIndex(index, if_not_exists=True).compile(
                        dialect=engine.dialect
                    )
                ).replace(
                    "CREATE INDEX IF NOT EXISTS",
                    "CREATE INDEX CONCURRENTLY IF NOT EXISTS",
                )
                conn.execute(text(statement))
            conn.execute(
                text(
                    f"CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_{model.__tablename__}_content_trgm ON {model.__tablename__} USING gin (content gin_trgm_ops)"
                )
            )
        print(
            "Text lookup, sorting and trigram indexes ready; research records unchanged."
        )


if __name__ == "__main__":
    main()

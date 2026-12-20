from sqlalchemy import create_engine, text, inspect
from sqlalchemy.orm import sessionmaker
from backend.config import settings
from backend.database.models import Base

engine = create_engine(settings.database_url, pool_pre_ping=True, pool_size=5, max_overflow=5)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


def init_db():
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(604192701)"))
        Base.metadata.create_all(conn)
        # Small additive migrations preserve existing schemas and authentication state.
        inspector = inspect(conn)
        for table in Base.metadata.sorted_tables:
            existing = {c["name"] for c in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name not in existing:
                    if not column.nullable:
                        raise RuntimeError(
                            f"Explicit migration required: {table.name}.{column.name}"
                        )
                    kind = column.type.compile(dialect=conn.dialect)
                    conn.execute(
                        text(f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {kind}')
                    )
        # Existing tables also need newly introduced lookup indexes.
        for table in Base.metadata.sorted_tables:
            for index in table.indexes:
                index.create(conn, checkfirst=True)


def get_db():
    with SessionLocal() as session:
        yield session

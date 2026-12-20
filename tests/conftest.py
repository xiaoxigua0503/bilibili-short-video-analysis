"""PostgreSQL integration tests use a disposable schema, never the research tables."""

import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session
from backend.database.models import Base, Account, Video
from backend.database.session import engine, get_db
from backend.main import app
from datetime import datetime, timezone


@pytest.fixture(scope="session")
def test_engine():
    schema = "test_gamescope_" + uuid.uuid4().hex
    with engine.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {schema}"))
    translated = engine.execution_options(schema_translate_map={None: schema})
    Base.metadata.create_all(translated)
    yield translated
    with engine.begin() as conn:
        conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))


@pytest.fixture
def db(test_engine):
    with test_engine.connect() as connection:
        transaction = connection.begin()
        with Session(
            connection, join_transaction_mode="create_savepoint", expire_on_commit=False
        ) as session:
            yield session
        transaction.rollback()


@pytest.fixture
def client(db):
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def sample(db):
    # Deliberately synthetic TEST records, scoped to disposable schema only.
    db.add(
        Account(
            id=900001, name="TEST_ONLY_测试账号", followers=10000, level=6, source="test-fixture"
        )
    )
    db.flush()
    for i in range(1, 5):
        db.add(
            Video(
                id=f"BVTEST{i:06d}",
                creator_id=900001,
                title=f"TEST_ONLY_测试游戏视频{i}",
                duration=i * 60,
                views=i * 100,
                likes=i * 10,
                favorites=i,
                shares=i,
                comments=i * 2,
                danmaku=i * 3,
                coins=i,
                game="TEST_GAME",
                category="单机游戏",
                gaming_evidence="test-fixture",
                published_at=datetime(2025, 1, i, 16, 0, tzinfo=timezone.utc),
                url="https://www.bilibili.com/",
                source="test-fixture",
            )
        )
    db.commit()
    return db

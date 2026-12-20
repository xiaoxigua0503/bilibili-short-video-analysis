"""Build derived NLP data once after collection stops; raw records are untouched."""
from backend.analytics.text_index import build_index
from backend.database.session import SessionLocal


def main():
    with SessionLocal() as db:
        db.connection(execution_options={"isolation_level": "REPEATABLE READ"})
        build_index(db)


if __name__ == "__main__":
    main()

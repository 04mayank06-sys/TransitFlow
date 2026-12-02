"""Synchronous database sessions for the single-process local application."""

import os
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.pool import StaticPool


class Base(DeclarativeBase):
    pass


def make_engine(url: str):
    parsed_url = make_url(url)
    if parsed_url.get_backend_name() != "sqlite":
        return create_engine(parsed_url, pool_pre_ping=True)

    options = {"connect_args": {"check_same_thread": False, "timeout": 10}}
    if parsed_url.database in (None, "", ":memory:"):
        options["poolclass"] = StaticPool
    database_engine = create_engine(parsed_url, **options)

    @event.listens_for(database_engine, "connect")
    def enable_foreign_keys(connection, _record):
        cursor = connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys = ON")
        finally:
            cursor.close()

    return database_engine


_default_db = Path(__file__).resolve().parent.parent / "data" / "transitflow.sqlite3"
_database_url = (
    os.getenv("TRANSITFLOW_DATABASE_URL")
    or os.getenv("DATABASE_URL")
    or f"sqlite:///{_default_db.as_posix()}"
)
engine = make_engine(_database_url)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def init_db(database_engine=None):
    from . import models  # Register mappings before creating the schema.

    selected_engine = engine if database_engine is None else database_engine
    database_file = selected_engine.url.database
    if selected_engine.url.get_backend_name() == "sqlite" and database_file and database_file != ":memory:":
        Path(database_file).parent.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(bind=selected_engine)


def get_db():
    with SessionLocal() as session:
        yield session

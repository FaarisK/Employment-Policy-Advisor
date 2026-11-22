"""PostgreSQL configuration and caller-owned units of work."""

import os
from contextlib import contextmanager
from functools import lru_cache
from typing import Iterator

from sqlalchemy import MetaData, create_engine, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention={
        "ix": "ix_%(table_name)s_%(column_0_name)s",
        "uq": "uq_%(table_name)s_%(column_0_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s",
    })


def get_database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("Set DATABASE_URL to a PostgreSQL connection URL.")
    if make_url(url).drivername != "postgresql+psycopg":
        raise ValueError("DATABASE_URL must use postgresql+psycopg://.")
    return url


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    # Lazy initialization lets offline migrations import metadata without connecting.
    return create_engine(
        get_database_url(),
        pool_pre_ping=True,
        connect_args={"options": "-c timezone=UTC"},
    )


@lru_cache(maxsize=1)
def _session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False)


def SessionLocal() -> Session:
    """Create a session; prefer get_db() for automatic commit/rollback and close."""
    return _session_factory()()


@contextmanager
def get_db() -> Iterator[Session]:
    """Commit the whole unit of work, or roll it all back on any exception."""
    with SessionLocal() as session, session.begin():
        yield session


def check_connection() -> bool:
    """Return True on success; connection errors propagate to the service owner."""
    with get_engine().connect() as connection:
        return connection.scalar(text("SELECT 1")) == 1

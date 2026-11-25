"""Engine and session factory. SQLite in WAL mode with foreign keys on."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from backend.config import get_settings

_engine: Engine | None = None
_factory: sessionmaker[Session] | None = None


def _on_connect(dbapi_conn, _record) -> None:  # pragma: no cover - trivial
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA foreign_keys=ON")
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA busy_timeout=5000")
    cur.close()


def get_engine() -> Engine:
    global _engine, _factory
    if _engine is None:
        s = get_settings()
        s.ensure_dirs()
        _engine = create_engine(s.sqlalchemy_url, connect_args={"check_same_thread": False}, future=True)
        if _engine.dialect.name == "sqlite":
            event.listen(_engine, "connect", _on_connect)
        _factory = sessionmaker(bind=_engine, expire_on_commit=False, future=True)
    return _engine


def reset_engine() -> None:
    """Used by tests after changing DATABASE_URL."""
    global _engine, _factory
    if _engine is not None:
        _engine.dispose()
    _engine, _factory = None, None


@contextmanager
def session_scope() -> Iterator[Session]:
    get_engine()
    assert _factory is not None
    s = _factory()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def init_db() -> None:
    """Bring the schema to the latest Alembic revision (creates the database on first run)."""
    from alembic import command
    from alembic.config import Config

    from backend.config import ROOT

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", get_settings().sqlalchemy_url)
    command.upgrade(cfg, "head")

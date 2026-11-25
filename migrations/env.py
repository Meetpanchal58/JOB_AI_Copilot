"""Alembic environment: uses the app's DATABASE_URL and models."""
from __future__ import annotations

from alembic import context
from sqlalchemy import engine_from_config, pool

from backend.config import get_settings
from backend.database.models import Base

config = context.config
if not config.get_main_option("sqlalchemy.url") or config.get_main_option("sqlalchemy.url", "").startswith("sqlite:///private"):
    get_settings().ensure_dirs()
    config.set_main_option("sqlalchemy.url", get_settings().sqlalchemy_url)
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(url=config.get_main_option("sqlalchemy.url"), target_metadata=target_metadata,
                      literal_binds=True, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(config.get_section(config.config_ini_section, {}), prefix="sqlalchemy.",
                                     poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, render_as_batch=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

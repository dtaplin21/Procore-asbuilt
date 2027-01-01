from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

# When running Alembic from backend/, imports resolve from this directory.
from config import settings, sqlalchemy_connect_args
from models.base import Base
import models.drawing_region  # noqa: F401
import models.drawing_overlay  # noqa: F401
import models.inspection_run  # noqa: F401
import models.review_queue_item  # noqa: F401
import models.document_extraction  # noqa: F401
import models.document_clue  # noqa: F401
import models.drawing_match_candidate  # noqa: F401
import models.drawing_text_element  # noqa: F401
import models.drawing_viewport  # noqa: F401
import models.drawing_symbol  # noqa: F401
import models.drawing_markup  # noqa: F401
import models.drawing_inspection_layer  # noqa: F401
import models.offline_sync  # noqa: F401
import models.procore_inspection_link  # noqa: F401
import models.rag_document  # noqa: F401
import models.inspection_discrepancy  # noqa: F401
import models.legend_reference  # noqa: F401
import models.models  # noqa: F401 — register ORM tables on Base.metadata


# Alembic Config object (reads settings from alembic.ini)
config = context.config

# Configure Python logging via alembic.ini
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Metadata used for autogenerate support
target_metadata = Base.metadata


def _database_url() -> str:
    # Use the same DATABASE_URL the app uses (from backend/.env via Settings)
    return settings.database_url


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url = _database_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    connectable = create_engine(
        _database_url(),
        poolclass=pool.NullPool,
        connect_args=sqlalchemy_connect_args(),
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

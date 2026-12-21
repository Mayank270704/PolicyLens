import sys
from logging.config import fileConfig
from pathlib import Path

from sqlalchemy import engine_from_config
from sqlalchemy import pool

from alembic import context

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# Import every model module so they're all registered on Base.metadata
# before autogenerate compares it against the database -- importing the
# models package (not just backend.app.models.base) is required here.
from backend.app import models as _models  # noqa: E402,F401
from backend.app.config import get_settings  # noqa: E402
from backend.app.models.base import Base  # noqa: E402

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# When the app migrates itself at startup (backend.app.database.init_db), it hands over its own
# connection and must keep its logging setup: fileConfig would disable uvicorn's existing loggers.
_app_connection = config.attributes.get("connection")

# Interpret the config file for Python logging (command-line alembic only).
if config.config_file_name is not None and _app_connection is None:
    fileConfig(config.config_file_name)

# The actual DB URL always comes from backend.app.config.get_settings()
# (which reads the DATABASE_URL env var, same as the running app) --
# never from a hardcoded value in alembic.ini, so migrations are always
# run against whichever database the app itself would connect to.
config.set_main_option("sqlalchemy.url", get_settings().database_url.replace("%", "%%"))

target_metadata = Base.metadata

# other values from the config, defined by the needs of env.py,
# can be acquired:
# my_important_option = config.get_main_option("my_important_option")
# ... etc.


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    This configures the context with just a URL
    and not an Engine, though an Engine is acceptable
    here as well.  By skipping the Engine creation
    we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.

    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode.

    In this scenario we need to create an Engine
    and associate a connection with the context.

    """
    if _app_connection is not None:
        context.configure(connection=_app_connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
        return

    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection, target_metadata=target_metadata
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

from logging.config import fileConfig
import os

from alembic import context
from sqlalchemy import engine_from_config, pool

from petmind.database import Base
from petmind import models

config = context.config
if config.config_file_name:
    fileConfig(config.config_file_name)
configured_url = config.get_main_option("sqlalchemy.url")
from petmind.config import get_settings
environment_url = os.getenv("PETMIND_DATABASE_URL") or get_settings().database_url
if environment_url and configured_url == "sqlite:///petmind.db":
    config.set_main_option("sqlalchemy.url", environment_url)
target_metadata = Base.metadata

def run_migrations_offline():
    context.configure(url=config.get_main_option("sqlalchemy.url"), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()

def run_migrations_online():
    connectable = engine_from_config(config.get_section(config.config_ini_section), prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, render_as_batch=connection.dialect.name == "sqlite")
        with context.begin_transaction():
            context.run_migrations()

run_migrations_offline() if context.is_offline_mode() else run_migrations_online()

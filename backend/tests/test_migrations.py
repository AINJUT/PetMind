import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text


ROOT = Path(__file__).resolve().parents[2]


def alembic_config(database_path):
    config = Config(str(ROOT / "backend" / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "backend" / "migrations"))
    config.set_main_option("sqlalchemy.url", "sqlite:///{}".format(database_path))
    return config


def test_empty_database_upgrades_to_head(tmp_path):
    path = tmp_path / "empty.db"
    command.upgrade(alembic_config(path), "head")
    tables = set(inspect(create_engine("sqlite:///{}".format(path))).get_table_names())
    assert {"users", "cats", "media_assets", "analyses", "provider_deliveries",
            "analysis_consents", "storage_deletion_jobs", "worker_heartbeats"} <= tables


def test_baseline_rows_survive_p0_upgrade(tmp_path):
    path = tmp_path / "baseline.db"
    config = alembic_config(path)
    command.upgrade(config, "0001")
    engine = create_engine("sqlite:///{}".format(path))
    with engine.begin() as connection:
        connection.execute(
            text("INSERT INTO users (id, kind, training_consent, created_at) VALUES "
                 "('user-1', 'guest', 0, CURRENT_TIMESTAMP)")
        )
    command.upgrade(config, "head")
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT id FROM users")) == "user-1"


def test_downgrade_and_reupgrade(tmp_path):
    path = tmp_path / "roundtrip.db"
    config = alembic_config(path)
    command.upgrade(config, "head")
    command.downgrade(config, "0001")
    command.upgrade(config, "head")
    engine = create_engine("sqlite:///{}".format(path))
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0005"


def test_observation_column_added_to_existing_database(tmp_path):
    path = tmp_path / "observation.db"
    config = alembic_config(path)
    command.upgrade(config, "0004")
    engine = create_engine("sqlite:///{}".format(path))
    assert "observation" not in {c["name"] for c in inspect(engine).get_columns("analyses")}
    command.upgrade(config, "head")
    assert "observation" in {c["name"] for c in inspect(engine).get_columns("analyses")}

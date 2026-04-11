from __future__ import annotations

from app.infrastructure.config.settings import (
    Settings,
    build_alembic_database_url,
    build_postgres_database_url,
    build_sync_database_url,
)


def test_build_postgres_database_url_encodes_credentials() -> None:
    database_url = build_postgres_database_url(
        user="postgres",
        password="lolfazenda1202@",
        host="postgres",
        port=5432,
        database="lol_matchmaking",
    )

    assert (
        database_url
        == "postgresql+asyncpg://postgres:lolfazenda1202%40@postgres:5432/lol_matchmaking"
    )


def test_settings_builds_database_url_from_postgres_env_fields() -> None:
    settings = Settings(
        _env_file=None,
        DATABASE_URL="",
        POSTGRES_HOST="postgres",
        POSTGRES_PORT=5432,
        POSTGRES_USER="postgres",
        POSTGRES_PASSWORD="secret@123",
        POSTGRES_DB="lol_matchmaking",
    )

    assert (
        settings.DATABASE_URL
        == "postgresql+asyncpg://postgres:secret%40123@postgres:5432/lol_matchmaking"
    )


def test_build_sync_database_url_swaps_async_driver() -> None:
    database_url = build_sync_database_url(
        "postgresql+asyncpg://postgres:secret%40123@postgres:5432/lol_matchmaking"
    )

    assert (
        database_url
        == "postgresql+psycopg2://postgres:secret%40123@postgres:5432/lol_matchmaking"
    )


def test_build_alembic_database_url_escapes_percent_signs() -> None:
    database_url = build_alembic_database_url(
        "postgresql+asyncpg://postgres:secret%40123@postgres:5432/lol_matchmaking"
    )

    assert (
        database_url
        == "postgresql+psycopg2://postgres:secret%%40123@postgres:5432/lol_matchmaking"
    )

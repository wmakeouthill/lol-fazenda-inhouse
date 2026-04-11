"""
Alembic Environment Configuration

Equivalente ao Liquibase do Spring - controla migrations do banco de dados.

Características:
- Suporte a migrations assíncronas
- Auto-geração de migrations baseado nas entidades SQLAlchemy
- Configuração via settings do Pydantic
"""

import asyncio
from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context

# Importar settings e base
from app.infrastructure.config.settings import (
    build_alembic_database_url,
    build_sync_database_url,
    settings,
)
from app.infrastructure.database.base import Base

# Importar TODAS as entidades para auto-geração funcionar
from app.domain.entities import (
    Player,
    Match,
    QueuePlayer,
    MatchVote,
    DiscordConfig,
    DiscordLolLink,
    Setting,
    EventInbox,
    IdempotencyRequest,
    MatchAcceptance,
    DraftAction,
)

# Constantes
SQLALCHEMY_URL_KEY = "sqlalchemy.url"

# this is the Alembic Config object
config = context.config

# Interpret the config file for Python logging.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Metadata das entidades para autogenerate
target_metadata = Base.metadata

# Sobrescrever URL do banco com settings
config.set_main_option(
    SQLALCHEMY_URL_KEY,
    build_alembic_database_url(settings.DATABASE_URL),
)


def run_migrations_offline() -> None:
    """
    Run migrations in 'offline' mode.
    
    Gera SQL sem conectar ao banco - útil para review de migrations.
    
    Uso:
        alembic upgrade head --sql
    """
    url = config.get_main_option(SQLALCHEMY_URL_KEY)
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,  # Detecta mudanças de tipo de coluna
        compare_server_default=True,  # Detecta mudanças em defaults
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    """Executa migrations com conexão ativa."""
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
        # Incluir schemas se necessário
        # include_schemas=True,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """
    Run migrations in 'online' mode with async engine.
    
    Cria engine assíncrono e executa migrations.
    """
    # Converter URL para sync para migrations (Alembic não suporta asyncpg diretamente)
    sync_url = build_sync_database_url(settings.DATABASE_URL)
    
    configuration = config.get_section(config.config_ini_section, {})
    configuration[SQLALCHEMY_URL_KEY] = sync_url
    
    connectable = async_engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    """
    Run migrations in 'online' mode.
    
    Conecta ao banco e executa migrations.
    """
    # Para migrations online com async, usar psycopg2 (sync)
    sync_url = build_sync_database_url(settings.DATABASE_URL)
    
    from sqlalchemy import create_engine
    
    connectable = create_engine(sync_url, poolclass=pool.NullPool)

    with connectable.connect() as connection:
        do_run_migrations(connection)


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

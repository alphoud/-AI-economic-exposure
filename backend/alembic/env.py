import asyncio
from logging.config import fileConfig
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config
from alembic import context

# 1. Import de nos paramètres et de nos modèles
from app.core.config import settings
from app.models import Base

# Configuration du logging Alembic depuis alembic.ini
config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# 2. C'est ici qu'on donne le catalogue de nos tables à Alembic !
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Exécution des migrations en mode 'offline' (génère le SQL sans se connecter)."""
    context.configure(
        url=settings.DATABASE_URL,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    """Applique les migrations sur la connexion active."""
    context.configure(
        connection=connection, 
        target_metadata=target_metadata,
        compare_type=True  # Détecte aussi les changements de type de colonnes
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Crée un moteur asynchrone pour exécuter les migrations avec asyncpg."""
    # On injecte dynamiquement l'URL de settings
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = settings.DATABASE_URL

    connectable = async_engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    """Point d'entrée principal pour exécuter les migrations en ligne."""
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
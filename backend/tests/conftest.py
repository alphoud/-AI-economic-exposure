import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app import models  # noqa: F401 - enregistre tous les modèles sur Base.metadata
from app.core.config import settings
from app.models.base import Base

_TEST_DB_NAME = "labor_oversight_test"
_db_initialized = False


def _get_test_urls() -> tuple[str, str]:
    """Construit les URLs admin ('postgres') et test ('job_market_test') depuis .env."""
    url = make_url(settings.DATABASE_URL)
    admin_url = url.set(database="postgres").render_as_string(hide_password=False)
    test_url = url.set(database=_TEST_DB_NAME).render_as_string(hide_password=False)
    return admin_url, test_url


async def _ensure_test_db_schema() -> None:
    """Crée la base de test isolée, active pg_trgm et crée les tables une seule fois."""
    global _db_initialized
    if _db_initialized:
        return

    admin_url, test_url = _get_test_urls()

    # 1. Création idempotente de la base de test (hors transaction via AUTOCOMMIT)
    admin_engine = create_async_engine(admin_url, poolclass=NullPool, isolation_level="AUTOCOMMIT")
    try:
        async with admin_engine.connect() as conn:
            exists = await conn.scalar(
                text("SELECT 1 FROM pg_database WHERE datname = :db_name"),
                {"db_name": _TEST_DB_NAME},
            )
            if not exists:
                await conn.execute(text(f'CREATE DATABASE "{_TEST_DB_NAME}"'))
    finally:
        await admin_engine.dispose()

    # 2. Activation de pg_trgm AVANT create_all (requis pour les index gin_trgm_ops)
    init_engine = create_async_engine(test_url, poolclass=NullPool)
    try:
        async with init_engine.begin() as conn:
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm;"))
            await conn.run_sync(Base.metadata.create_all)
    finally:
        await init_engine.dispose()

    _db_initialized = True


@pytest_asyncio.fixture
async def test_session_factory():
    """
    Fournit une fabrique AsyncSession dédiée à job_market_test (NullPool pour éviter
    tout conflit de boucle asyncio entre tests), avec remise à zéro propre des tables.
    """
    await _ensure_test_db_schema()
    _, test_url = _get_test_urls()

    engine = create_async_engine(test_url, poolclass=NullPool)
    session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )

    table_names = ", ".join(t.name for t in reversed(Base.metadata.sorted_tables))
    if table_names:
        async with engine.begin() as conn:
            await conn.execute(text(f"TRUNCATE TABLE {table_names} RESTART IDENTITY CASCADE;"))

    try:
        yield session_factory
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def db_session(test_session_factory):
    """Fournit une session asynchrone prête à l'emploi sur job_market_test."""
    async with test_session_factory() as session:
        yield session


@pytest.fixture
def mock_greenhouse_payload():
    """
    Simule la réponse JSON brute renvoyée par l'API Greenhouse.
    Permet de tester le parsing sans dépendre du réseau Internet.
    """
    return {
        "jobs": [
            {
                "id": 999001,
                "title": "Backend Python Engineer",
                "location": {"name": "Hybrid"},
                "offices": [{"name": "Paris, France"}],
                "departments": [{"name": "Engineering"}],
                "first_published": "2026-03-15T10:00:00Z",
                "absolute_url": "https://boards.greenhouse.io/test/jobs/999001",
                "content": "<p>Recherche ingénieur expert Python et PostgreSQL.</p>"
            },
            {
                "id": 999002,
                "title": "Account Executive",
                "location": {"name": "Remote"},
                "offices": [],
                "departments": [{"name": "Sales"}],
                "first_published": "2026-03-16T14:30:00Z",
                "absolute_url": "https://boards.greenhouse.io/test/jobs/999002",
                "content": "<p>Recherche commercial B2B secteur tech.</p>"
            }
        ]
    }

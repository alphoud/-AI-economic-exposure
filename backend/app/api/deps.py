from typing import AsyncGenerator
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.db import AsyncSessionLocal


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    Fournisseur de session PostgreSQL asynchrone pour FastAPI.
    Garantit l'ouverture d'une transaction propre et sa fermeture systématique
    à la fin de chaque requête HTTP (évite les fuites de connexions).
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()
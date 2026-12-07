from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from app.core.config import settings

# 1. Création du moteur asynchrone avec asyncpg
engine = create_async_engine(
    settings.DATABASE_URL,
    echo=False,           # Mettre à True si tu souhaites voir défiler toutes les requêtes SQL brutes
    pool_pre_ping=True,   # Vérifie la santé de la connexion avant de l'utiliser
    pool_size=10,         # Nombre de connexions maintenues ouvertes dans le pool
    max_overflow=20       # Connexions supplémentaires autorisées en cas de pic de trafic
)

# 2. Fabrique de sessions asynchrones
AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False, # Évite de recharger inutilement les objets après un commit
    autoflush=False
)
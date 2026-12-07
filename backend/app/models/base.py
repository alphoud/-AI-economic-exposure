from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """
    Classe parente commune à tous les modèles SQLAlchemy 2.0.
    Elle centralise les métadonnées (metadata) nécessaires à Alembic
    pour détecter automatiquement les créations et modifications de tables.
    """
    pass
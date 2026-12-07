from __future__ import annotations
from sqlalchemy import String, Integer, BigInteger, ForeignKey, Index
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base


class Skill(Base):
    """
    Compétence normalisée (alignée sur le référentiel européen ESCO).
    Chaque compétence est unique dans cette table.
    """
    __tablename__ = "skills"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(150), unique=True, nullable=False)
    esco_uri: Mapped[str | None] = mapped_column(String(255), nullable=True)
    category: Mapped[str] = mapped_column(String(50), nullable=False)  # ex: 'TECHNICAL', 'TOOL', 'SOFT'

    # Relations
    aliases: Mapped[list["SkillAlias"]] = relationship("SkillAlias", back_populates="skill", cascade="all, delete-orphan")
    job_offers: Mapped[list["JobOffer"]] = relationship(
        "JobOffer", 
        secondary="job_skills", 
        back_populates="skills"
    )


class SkillAlias(Base):
    """
    Variantes orthographiques, acronymes et traductions pointant vers une compétence officielle.
    Ex: 'Postgres', 'PSQL', 'Postgresql Database' -> 'PostgreSQL'
    """
    __tablename__ = "skill_aliases"

    alias_name: Mapped[str] = mapped_column(String(150), primary_key=True)
    skill_id: Mapped[int] = mapped_column(
        Integer, 
        ForeignKey("skills.id", ondelete="CASCADE"), 
        nullable=False
    )

    skill: Mapped["Skill"] = relationship("Skill", back_populates="aliases")


class JobSkill(Base):
    """
    Table d'association Many-to-Many entre les offres d'emploi et les compétences.
    Clé primaire composite (job_offer_id, skill_id) ultra-performante.
    """
    __tablename__ = "job_skills"

    job_offer_id: Mapped[int] = mapped_column(
        BigInteger, 
        ForeignKey("job_offers.id", ondelete="CASCADE"), 
        primary_key=True
    )
    skill_id: Mapped[int] = mapped_column(
        Integer, 
        ForeignKey("skills.id", ondelete="CASCADE"), 
        primary_key=True
    )

    __table_args__ = (
        Index("idx_job_skills_skill_offer", "skill_id", "job_offer_id"),
    )
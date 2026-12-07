from datetime import datetime, date, timezone
from sqlalchemy import (
    String, Text, Integer, BigInteger, Date, DateTime, 
    ForeignKey, UniqueConstraint, Index, CheckConstraint
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base
from sqlalchemy.dialects.postgresql import JSONB


class JobOffer(Base):
    __tablename__ = "job_offers"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    # 3NF Stricte : rattaché uniquement à company_sources
    company_source_id: Mapped[int] = mapped_column(
        Integer, 
        ForeignKey("company_sources.id", ondelete="RESTRICT"), 
        nullable=False
    )
    ats_requisition_id: Mapped[str] = mapped_column(String(150), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    location: Mapped[str | None] = mapped_column(String(150), nullable=True)
    contract_type: Mapped[str | None] = mapped_column(String(50), nullable=True)    
    normalized_role: Mapped[str | None] = mapped_column(String(100), nullable=True)
    experience_level: Mapped[str | None] = mapped_column(String(50), nullable=True)
    llm_output_json: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    workplace_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    job_category: Mapped[str | None] = mapped_column(String(100), nullable=True)
    industry_domain: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # ---------------------------------------
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    text_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    published_at: Mapped[date | None] = mapped_column(Date, nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), 
        default=lambda: datetime.now(timezone.utc), 
        nullable=False
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), 
        default=lambda: datetime.now(timezone.utc), 
        nullable=False
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    
    # Référence vers le run de crawl qui a découvert l'offre pour la première fois
    first_seen_run_id: Mapped[int] = mapped_column(
        Integer, 
        ForeignKey("crawl_runs.id", ondelete="RESTRICT"), 
        nullable=False
    )
    consecutive_absent_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    __table_args__ = (
        UniqueConstraint("company_source_id", "ats_requisition_id", name="unique_source_requisition"),
        Index("idx_job_offers_source_active", "company_source_id", postgresql_where=(closed_at.is_(None))),
        Index("idx_job_offers_last_seen", "last_seen_at"),
        
         # Tri direct des offres actives pour GET /api/v1/jobs (sans trier les offres closes)
        Index(
            "idx_job_offers_active_last_seen",
            last_seen_at.desc(),
            postgresql_where=(closed_at.is_(None)),
        ),
        # Recherche sous-chaîne ILIKE '%...%' indexée sur les colonnes actives à forte cardinalité
        Index(
            "idx_job_offers_location_trgm",
            "location",
            postgresql_using="gin",
            postgresql_ops={"location": "gin_trgm_ops"},
            postgresql_where=(closed_at.is_(None)),
        ),
        Index(
            "idx_job_offers_category_trgm",
            "job_category",
            postgresql_using="gin",
            postgresql_ops={"job_category": "gin_trgm_ops"},
            postgresql_where=(closed_at.is_(None)),
        ),
        Index(
            "idx_job_offers_title_trgm",
            "title",
            postgresql_using="gin",
            postgresql_ops={"title": "gin_trgm_ops"},
            postgresql_where=(closed_at.is_(None)),
        ),
    )

    source: Mapped["CompanySource"] = relationship("CompanySource", back_populates="offers")
    events: Mapped[list["OfferEvent"]] = relationship("OfferEvent", back_populates="offer")
    
    # Nouvelle relation Many-to-Many vers les compétences ESCO
    skills: Mapped[list["Skill"]] = relationship(
        "Skill", 
        secondary="job_skills", 
        back_populates="job_offers"
    )


class OfferEvent(Base):
    """Journal d'audit immuable des événements de vie des offres."""
    __tablename__ = "offer_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    job_offer_id: Mapped[int] = mapped_column(
        BigInteger, 
        ForeignKey("job_offers.id", ondelete="RESTRICT"), 
        nullable=False
    )
    crawl_run_id: Mapped[int] = mapped_column(
        Integer, 
        ForeignKey("crawl_runs.id", ondelete="RESTRICT"), 
        nullable=False
    )
    event_type: Mapped[str] = mapped_column(String(20), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), 
        default=lambda: datetime.now(timezone.utc), 
        nullable=False
    )

    __table_args__ = (
        CheckConstraint("event_type IN ('APPEARED', 'CHANGED', 'ABSENT', 'CLOSED', 'REOPENED')", name="check_event_type"),
        Index("idx_offer_events_type_date", "event_type", "occurred_at"),
    )

    offer: Mapped["JobOffer"] = relationship("JobOffer", back_populates="events")
from datetime import datetime, timezone
from sqlalchemy import String, Text, Boolean, Integer, DateTime, ForeignKey, CheckConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base


class Company(Base):
    __tablename__ = "companies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(150), unique=True, nullable=False)
    sector: Mapped[str] = mapped_column(String(100), nullable=False)
    logo_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), 
        default=lambda: datetime.now(timezone.utc), 
        nullable=False
    )

    sources: Mapped[list["CompanySource"]] = relationship("CompanySource", back_populates="company")


class CompanySource(Base):
    __tablename__ = "company_sources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(
        Integer, 
        ForeignKey("companies.id", ondelete="RESTRICT"), 
        nullable=False
    )
    ats_type: Mapped[str] = mapped_column(String(50), nullable=False)
    tenant_identifier: Mapped[str] = mapped_column(String(150), nullable=False)
    api_base_url: Mapped[str] = mapped_column(Text, nullable=False)
    country_code: Mapped[str] = mapped_column(String(10), default="FR", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_scraped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    health_status: Mapped[str] = mapped_column(String(20), default="HEALTHY", nullable=False)

    __table_args__ = (
        CheckConstraint("ats_type IN ('GREENHOUSE', 'LEVER', 'WORKDAY')", name="check_ats_type"),
        CheckConstraint("health_status IN ('HEALTHY', 'DEGRADED', 'BROKEN')", name="check_health_status"),
    )

    company: Mapped["Company"] = relationship("Company", back_populates="sources")
    crawl_runs: Mapped[list["CrawlRun"]] = relationship("CrawlRun", back_populates="source")
    offers: Mapped[list["JobOffer"]] = relationship("JobOffer", back_populates="source")
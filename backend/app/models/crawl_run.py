from datetime import datetime, timezone
from sqlalchemy import String, Text, Boolean, Integer, DateTime, ForeignKey, CheckConstraint, Index
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base


class CrawlRun(Base):
    __tablename__ = "crawl_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_source_id: Mapped[int] = mapped_column(
        Integer, 
        ForeignKey("company_sources.id", ondelete="RESTRICT"), 
        nullable=False
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    offers_found_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_baseline: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), 
        default=lambda: datetime.now(timezone.utc), 
        nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint("status IN ('RUNNING', 'SUCCESS', 'FAILED', 'ANOMALY')", name="check_crawl_status"),
        Index("idx_crawl_runs_source_status", "company_source_id", "status", "finished_at"),
    )

    source: Mapped["CompanySource"] = relationship("CompanySource", back_populates="crawl_runs")
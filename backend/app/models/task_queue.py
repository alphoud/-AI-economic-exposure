from __future__ import annotations
from datetime import datetime, timezone
from sqlalchemy import String, Text, Integer, BigInteger, DateTime, Index, CheckConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base


class TaskQueue(Base):
    """
    File de messages asynchrone PostgreSQL 16 (remplace Redis).
    Conçue pour être consommée par les workers d'alertes 
    via SELECT ... FOR UPDATE SKIP LOCKED.
    """
    __tablename__ = "task_queue"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    task_type: Mapped[str] = mapped_column(String(100), nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="PENDING", nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    run_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), 
        default=lambda: datetime.now(timezone.utc), 
        nullable=False
    )
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint("status IN ('PENDING', 'PROCESSING', 'COMPLETED', 'FAILED')", name="check_task_status"),
        Index("idx_task_queue_status_run", "status", "run_at"),
         # Index minuscule qui ignore l'historique COMPLETED / FAILED
        Index(
            "idx_task_queue_active",
            "task_type",
            "status",
            "run_at",
            postgresql_where=status.in_(("PENDING", "PROCESSING")),
        ),
    )
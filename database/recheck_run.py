from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import CheckConstraint, Column, DateTime, Index, Text
from sqlmodel import Field, SQLModel

from enums import RefreshRunStatus


def _get_utc_now() -> datetime:
    return datetime.now(timezone.utc)


class RecheckRun(SQLModel, table=True):
    __tablename__ = "recheck_run"
    __table_args__ = (
        CheckConstraint(
            "status IN ("
            + ", ".join(f"'{status.value}'" for status in RefreshRunStatus)
            + ")",
            name="ck_recheck_run_status",
        ),
        Index("ix_recheck_run_started_at", "started_at"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)

    reports_rechecked: int = 0
    window_reports_rechecked: int = 0
    reports_changed: int = 0
    reports_without_text: int = 0
    halt_reason: Optional[str] = Field(
        default=None, sa_column=Column(Text, nullable=True)
    )
    failure_reason: Optional[str] = Field(
        default=None, sa_column=Column(Text, nullable=True)
    )

    started_at: datetime = Field(
        default_factory=_get_utc_now,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    finished_at: Optional[datetime] = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )

    status: RefreshRunStatus = Field(
        default=RefreshRunStatus.RUNNING, sa_column=Column(Text, nullable=False)
    )

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import CheckConstraint, Column, DateTime, Index, Text
from sqlmodel import Field, SQLModel

import database.recheck_run  # noqa: F401 registers RecheckRun so the foreign key resolves
from enums import ReportRecheckOutcome


def _get_utc_now() -> datetime:
    return datetime.now(timezone.utc)


class ReportRecheck(SQLModel, table=True):
    __tablename__ = "report_recheck"
    __table_args__ = (
        CheckConstraint(
            "outcome IN ("
            + ", ".join(f"'{outcome.value}'" for outcome in ReportRecheckOutcome)
            + ")",
            name="ck_report_recheck_outcome",
        ),
        CheckConstraint(
            f"(outcome = '{ReportRecheckOutcome.NO_TEXT.value}') = (fetched_content_hash IS NULL)",
            name="ck_report_recheck_fetched_content_hash",
        ),
        CheckConstraint(
            f"(outcome = '{ReportRecheckOutcome.CHANGED.value}') = (fetched_content IS NOT NULL)",
            name="ck_report_recheck_fetched_content",
        ),
        CheckConstraint(
            f"outcome = '{ReportRecheckOutcome.CHANGED.value}' OR outdated_copy_content IS NULL",
            name="ck_report_recheck_outdated_copy_content",
        ),
        Index("ix_report_recheck_report_id_checked_at", "report_id", "checked_at"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)

    report_id: str = Field(sa_column=Column(Text, nullable=False))
    fetched_content_hash: Optional[str] = Field(
        default=None, sa_column=Column(Text, nullable=True)
    )
    fetched_content: Optional[str] = Field(
        default=None, sa_column=Column(Text, nullable=True)
    )
    outdated_copy_content: Optional[str] = Field(
        default=None, sa_column=Column(Text, nullable=True)
    )

    checked_at: datetime = Field(
        default_factory=_get_utc_now,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )

    outcome: ReportRecheckOutcome = Field(sa_column=Column(Text, nullable=False))

    recheck_run_id: int = Field(foreign_key="recheck_run.id")

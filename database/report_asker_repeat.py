from typing import Optional

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel

import database.report_asker  # noqa: F401 registers ReportAsker so the foreign key resolves
import database.speech  # noqa: F401 registers Report and Speech so the foreign key resolves
from enums import RepeatKind, RepeatRule


class ReportAskerRepeat(SQLModel, table=True):
    __tablename__ = "report_asker_repeat"
    __table_args__ = (
        UniqueConstraint(
            "report_asker_id",
            "kept_report_id",
            name="uq_report_asker_repeat_report_asker_id_kept_report_id",
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)

    rule: RepeatRule
    kind: RepeatKind

    report_asker_id: int = Field(foreign_key="report_asker.id")
    kept_report_id: int = Field(foreign_key="report.id", index=True)

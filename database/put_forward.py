from typing import Optional

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel

import database.report  # noqa: F401 registers Report so the foreign key resolves
import database.speaker  # noqa: F401 registers Speaker so the foreign key resolves
from enums import PutForwardKind, PutForwardRole, PutForwardRule


class PutForward(SQLModel, table=True):
    __tablename__ = "put_forward"
    __table_args__ = (
        UniqueConstraint(
            "sprs_report_id",
            "kind",
            "role",
            "ordinal",
            "printed_name",
            name="uq_put_forward_sprs_report_id_kind_role_ordinal_printed_name",
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)

    kind: PutForwardKind
    role: PutForwardRole
    rule: PutForwardRule
    printed_name: str
    on_behalf_of: Optional[str] = None
    extract: Optional[str] = None
    ordinal: int

    sprs_report_id: str = Field(foreign_key="report.report_id", index=True)
    speaker_id: Optional[int] = Field(
        default=None, foreign_key="speaker.id", index=True
    )

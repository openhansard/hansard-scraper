from typing import Optional

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel

import database.recorded_dissent  # noqa: F401 registers RecordedDissent so the foreign key resolves
import database.speaker  # noqa: F401 registers Speaker so the foreign key resolves
from enums import DivisionVoteNameRule, RecordedDissentSource


class RecordedDissentMember(SQLModel, table=True):
    __tablename__ = "recorded_dissent_member"
    __table_args__ = (
        UniqueConstraint(
            "recorded_dissent_id",
            "list_source",
            "ordinal",
            name="uq_recorded_dissent_member_dissent_id_list_source_ordinal",
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)

    ordinal: int
    printed_name: str
    list_source: RecordedDissentSource
    name_rule: Optional[DivisionVoteNameRule] = None

    recorded_dissent_id: int = Field(foreign_key="recorded_dissent.id", index=True)
    speaker_id: Optional[int] = Field(
        default=None, foreign_key="speaker.id", index=True
    )

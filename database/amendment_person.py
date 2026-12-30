from typing import Optional

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel

import database.amendment  # noqa: F401 registers Amendment so the foreign key resolves
import database.speaker  # noqa: F401 registers Speaker so the foreign key resolves
from enums import PutForwardRole, PutForwardRule


class AmendmentPerson(SQLModel, table=True):
    __tablename__ = "amendment_person"
    __table_args__ = (
        UniqueConstraint(
            "amendment_id",
            "role",
            "printed_name",
            name="uq_amendment_person_amendment_id_role_printed_name",
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)

    role: PutForwardRole
    rule: PutForwardRule
    printed_name: str

    amendment_id: int = Field(foreign_key="amendment.id")
    speaker_id: Optional[int] = Field(
        default=None, foreign_key="speaker.id", index=True
    )

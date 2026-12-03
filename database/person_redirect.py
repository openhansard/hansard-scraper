from datetime import datetime, timezone

from sqlalchemy import Column, DateTime
from sqlmodel import Field, SQLModel

import database.person  # noqa: F401 registers Person so the foreign key resolves


def _get_utc_now() -> datetime:
    return datetime.now(timezone.utc)


class PersonRedirect(SQLModel, table=True):
    __tablename__ = "person_redirect"

    old_person_id: int = Field(
        primary_key=True, sa_column_kwargs={"autoincrement": False}
    )
    old_canonical_name: str

    created_at: datetime = Field(
        default_factory=_get_utc_now,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )

    person_id: int = Field(foreign_key="person.id")

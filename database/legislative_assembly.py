from datetime import date

from sqlmodel import Field, SQLModel


class LegislativeAssembly(SQLModel, table=True):
    __tablename__ = "legislative_assembly"

    election_year: int = Field(
        primary_key=True, sa_column_kwargs={"autoincrement": False}
    )

    polling_day: date
    first_sitting_date: date
    last_sitting_date: date
    constitutional_order: str
    polling_day_source_url: str
    opening_masthead: str

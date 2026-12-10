from dataclasses import dataclass
from typing import Optional

from sqlmodel import Session, col, delete, select

from database.recorded_dissent_member import RecordedDissentMember
from enums import DivisionVoteNameRule, RecordedDissentSource


@dataclass(frozen=True)
class RecordedDissentMemberRow:
    recorded_dissent_id: int
    list_source: RecordedDissentSource
    ordinal: int
    printed_name: str
    speaker_id: Optional[int]
    name_rule: Optional[DivisionVoteNameRule]


class CRUDRecordedDissentMember:
    def __init__(self, session: Session):
        self.session = session

    def add_many(self, members: list[RecordedDissentMember]) -> None:
        self.session.add_all(members)
        self.session.flush()

    def get_rows_by_recorded_dissent_ids_and_list_source(
        self, recorded_dissent_ids: list[int], list_source: RecordedDissentSource
    ) -> list[RecordedDissentMemberRow]:
        statement = (
            select(
                RecordedDissentMember.recorded_dissent_id,
                RecordedDissentMember.list_source,
                RecordedDissentMember.ordinal,
                RecordedDissentMember.printed_name,
                RecordedDissentMember.speaker_id,
                RecordedDissentMember.name_rule,
            )
            .where(
                col(RecordedDissentMember.recorded_dissent_id).in_(recorded_dissent_ids)
            )
            .where(RecordedDissentMember.list_source == list_source)
            .order_by(
                RecordedDissentMember.recorded_dissent_id,
                RecordedDissentMember.ordinal,
            )
        )
        return [
            RecordedDissentMemberRow(*row) for row in self.session.exec(statement).all()
        ]

    def delete_by_recorded_dissent_ids_and_list_source(
        self, recorded_dissent_ids: list[int], list_source: RecordedDissentSource
    ) -> int:
        statement = (
            delete(RecordedDissentMember)
            .where(
                col(RecordedDissentMember.recorded_dissent_id).in_(recorded_dissent_ids)
            )
            .where(col(RecordedDissentMember.list_source) == list_source)
        )

        return self.session.exec(statement).rowcount

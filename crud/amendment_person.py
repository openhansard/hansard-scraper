from dataclasses import dataclass
from typing import Optional

from sqlmodel import Session, delete, select

from database.amendment_person import AmendmentPerson
from enums import PutForwardRole, PutForwardRule


@dataclass(frozen=True)
class AmendmentPersonRow:
    role: PutForwardRole
    rule: PutForwardRule
    printed_name: str
    amendment_id: int
    speaker_id: Optional[int]


class CRUDAmendmentPerson:
    def __init__(self, session: Session):
        self.session = session

    def add_many(self, amendment_persons: list[AmendmentPerson]) -> None:
        self.session.add_all(amendment_persons)
        self.session.flush()

    def get_rows(self) -> list[AmendmentPersonRow]:
        statement = select(
            AmendmentPerson.role,
            AmendmentPerson.rule,
            AmendmentPerson.printed_name,
            AmendmentPerson.amendment_id,
            AmendmentPerson.speaker_id,
        ).order_by(
            AmendmentPerson.amendment_id,
            AmendmentPerson.role,
            AmendmentPerson.printed_name,
        )
        return [AmendmentPersonRow(*row) for row in self.session.exec(statement).all()]

    def delete_all(self) -> int:
        statement = delete(AmendmentPerson)

        return self.session.exec(statement).rowcount

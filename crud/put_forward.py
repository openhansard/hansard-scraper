from dataclasses import dataclass
from typing import Optional

from sqlmodel import Session, col, delete, select

from database.put_forward import PutForward
from enums import PutForwardKind, PutForwardRole, PutForwardRule


@dataclass(frozen=True)
class PutForwardRow:
    id: int
    kind: PutForwardKind
    role: PutForwardRole
    rule: PutForwardRule
    printed_name: str
    on_behalf_of: Optional[str]
    extract: Optional[str]
    ordinal: int
    sprs_report_id: str
    speaker_id: Optional[int]


class CRUDPutForward:
    def __init__(self, session: Session):
        self.session = session

    def add_many(self, put_forwards: list[PutForward]) -> None:
        self.session.add_all(put_forwards)
        self.session.flush()

    def get_rows(self) -> list[PutForwardRow]:
        statement = select(
            PutForward.id,
            PutForward.kind,
            PutForward.role,
            PutForward.rule,
            PutForward.printed_name,
            PutForward.on_behalf_of,
            PutForward.extract,
            PutForward.ordinal,
            PutForward.sprs_report_id,
            PutForward.speaker_id,
        ).order_by(
            PutForward.sprs_report_id,
            PutForward.kind,
            PutForward.role,
            PutForward.ordinal,
            PutForward.printed_name,
        )
        return [PutForwardRow(*row) for row in self.session.exec(statement).all()]

    def get_rows_by_sprs_report_ids(
        self, sprs_report_ids: list[str]
    ) -> list[PutForwardRow]:
        statement = (
            select(
                PutForward.id,
                PutForward.kind,
                PutForward.role,
                PutForward.rule,
                PutForward.printed_name,
                PutForward.on_behalf_of,
                PutForward.extract,
                PutForward.ordinal,
                PutForward.sprs_report_id,
                PutForward.speaker_id,
            )
            .where(col(PutForward.sprs_report_id).in_(sprs_report_ids))
            .order_by(
                PutForward.sprs_report_id,
                PutForward.kind,
                PutForward.role,
                PutForward.ordinal,
                PutForward.printed_name,
            )
        )
        return [PutForwardRow(*row) for row in self.session.exec(statement).all()]

    def delete_by_sprs_report_ids(self, sprs_report_ids: list[str]) -> int:
        statement = delete(PutForward).where(
            col(PutForward.sprs_report_id).in_(sprs_report_ids)
        )

        return self.session.exec(statement).rowcount

    def delete_all(self) -> int:
        statement = delete(PutForward)

        return self.session.exec(statement).rowcount

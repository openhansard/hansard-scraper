from dataclasses import dataclass
from typing import Optional

from sqlmodel import Session, col, delete, func, or_, select

from database.amendment import Amendment
from enums import AmendmentOutcome, AmendmentTarget, PutForwardRule


@dataclass(frozen=True)
class AmendmentRow:
    id: int
    target: AmendmentTarget
    target_motion: Optional[str]
    ordinal: int
    change_number: int
    printed_text: Optional[str]
    outcome: Optional[AmendmentOutcome]
    outcome_text: Optional[str]
    outcome_ordinal: Optional[int]
    implied_outcome: Optional[AmendmentOutcome]
    implied_outcome_text: Optional[str]
    implied_outcome_ordinal: Optional[int]
    motion_ordinal: Optional[int]
    printed_name: Optional[str]
    rule: Optional[PutForwardRule]
    on_behalf_of: Optional[str]
    sprs_report_id: str
    outcome_sprs_report_id: Optional[str]
    motion_sprs_report_id: Optional[str]
    speaker_id: Optional[int]
    amends_id: Optional[int]


class CRUDAmendment:
    def __init__(self, session: Session):
        self.session = session

    def add_many(self, amendments: list[Amendment]) -> None:
        self.session.add_all(amendments)
        self.session.flush()

    def get_rows(self) -> list[AmendmentRow]:
        statement = select(
            Amendment.id,
            Amendment.target,
            Amendment.target_motion,
            Amendment.ordinal,
            Amendment.change_number,
            Amendment.printed_text,
            Amendment.outcome,
            Amendment.outcome_text,
            Amendment.outcome_ordinal,
            Amendment.implied_outcome,
            Amendment.implied_outcome_text,
            Amendment.implied_outcome_ordinal,
            Amendment.motion_ordinal,
            Amendment.printed_name,
            Amendment.rule,
            Amendment.on_behalf_of,
            Amendment.sprs_report_id,
            Amendment.outcome_sprs_report_id,
            Amendment.motion_sprs_report_id,
            Amendment.speaker_id,
            Amendment.amends_id,
        ).order_by(Amendment.sprs_report_id, Amendment.ordinal, Amendment.change_number)
        return [AmendmentRow(*row) for row in self.session.exec(statement).all()]

    def get_distinct_sprs_report_ids_by_sprs_report_ids(
        self, sprs_report_ids: list[str]
    ) -> list[str]:
        statement = (
            select(Amendment.sprs_report_id)
            .where(col(Amendment.sprs_report_id).in_(sprs_report_ids))
            .distinct()
        )
        return list(self.session.exec(statement).all())

    def get_count_by_cited_sprs_report_id(self, sprs_report_id: str) -> int:
        statement = (
            select(func.count())
            .select_from(Amendment)
            .where(
                or_(
                    Amendment.sprs_report_id == sprs_report_id,
                    Amendment.outcome_sprs_report_id == sprs_report_id,
                    Amendment.motion_sprs_report_id == sprs_report_id,
                )
            )
        )
        return self.session.exec(statement).one()

    def delete_all(self) -> int:
        statement = delete(Amendment)

        return self.session.exec(statement).rowcount

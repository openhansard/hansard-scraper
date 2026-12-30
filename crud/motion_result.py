from dataclasses import dataclass

from sqlmodel import Session, delete, func, or_, select

from database.motion_result import MotionResult
from enums import MotionResultKind


@dataclass(frozen=True)
class MotionResultRow:
    ordinal: int
    result: MotionResultKind
    result_text: str
    result_ordinal: int
    sprs_report_id: str
    result_sprs_report_id: str


class CRUDMotionResult:
    def __init__(self, session: Session):
        self.session = session

    def add_many(self, motion_results: list[MotionResult]) -> None:
        self.session.add_all(motion_results)
        self.session.flush()

    def get_rows(self) -> list[MotionResultRow]:
        statement = select(
            MotionResult.ordinal,
            MotionResult.result,
            MotionResult.result_text,
            MotionResult.result_ordinal,
            MotionResult.sprs_report_id,
            MotionResult.result_sprs_report_id,
        ).order_by(MotionResult.sprs_report_id, MotionResult.ordinal)
        return [MotionResultRow(*row) for row in self.session.exec(statement).all()]

    def get_count_by_cited_sprs_report_id(self, sprs_report_id: str) -> int:
        statement = (
            select(func.count())
            .select_from(MotionResult)
            .where(
                or_(
                    MotionResult.sprs_report_id == sprs_report_id,
                    MotionResult.result_sprs_report_id == sprs_report_id,
                )
            )
        )
        return self.session.exec(statement).one()

    def delete_all(self) -> int:
        statement = delete(MotionResult)

        return self.session.exec(statement).rowcount

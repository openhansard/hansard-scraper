from datetime import date

from sqlalchemy import update
from sqlmodel import Session, col, delete, select

from database.recorded_dissent import RecordedDissent
from enums import RecordedDissentSource
from utils.recorded_dissent_update import RecordedDissentUpdate


class CRUDRecordedDissent:
    def __init__(self, session: Session):
        self.session = session

    def add_many(self, recorded_dissents: list[RecordedDissent]) -> None:
        self.session.add_all(recorded_dissents)
        self.session.flush()

    def get_by_ids(self, recorded_dissent_ids: list[int]) -> list[RecordedDissent]:
        statement = (
            select(RecordedDissent)
            .where(col(RecordedDissent.id).in_(recorded_dissent_ids))
            .order_by(col(RecordedDissent.id))
        )
        return list(self.session.exec(statement).all())

    def get_by_sprs_report_ids_and_source(
        self, sprs_report_ids: list[str], source: RecordedDissentSource
    ) -> list[RecordedDissent]:
        statement = (
            select(RecordedDissent)
            .where(col(RecordedDissent.sprs_report_id).in_(sprs_report_ids))
            .where(RecordedDissent.source == source)
            .order_by(
                col(RecordedDissent.sprs_report_id),
                col(RecordedDissent.report_dissent_number),
            )
        )
        return list(self.session.exec(statement).all())

    def get_by_sitting_dates_and_source(
        self, sitting_dates: list[date], source: RecordedDissentSource
    ) -> list[RecordedDissent]:
        statement = (
            select(RecordedDissent)
            .where(col(RecordedDissent.sitting_date).in_(sitting_dates))
            .where(RecordedDissent.source == source)
            .order_by(col(RecordedDissent.sitting_date), col(RecordedDissent.id))
        )
        return list(self.session.exec(statement).all())

    def delete_by_ids(self, recorded_dissent_ids: list[int]) -> int:
        statement = delete(RecordedDissent).where(
            col(RecordedDissent.id).in_(recorded_dissent_ids)
        )

        return self.session.exec(statement).rowcount

    def update_many(
        self, recorded_dissent_updates: list[RecordedDissentUpdate]
    ) -> None:
        if not recorded_dissent_updates:
            return

        self.session.execute(
            update(RecordedDissent),
            [
                {
                    "id": recorded_dissent_update.id,
                    "sitting_date": recorded_dissent_update.sitting_date,
                    "parliament_number": recorded_dissent_update.parliament_number,
                    "speech_ordinal": recorded_dissent_update.speech_ordinal,
                    "choice": recorded_dissent_update.choice,
                    "list_status": recorded_dissent_update.list_status,
                    "printed_list": recorded_dissent_update.printed_list,
                    "question_text": recorded_dissent_update.question_text,
                    "question_speech_ordinal": recorded_dissent_update.question_speech_ordinal,
                    "question_source": recorded_dissent_update.question_source,
                    "question_referred_text": recorded_dissent_update.question_referred_text,
                    "question_referred_speech_ordinal": recorded_dissent_update.question_referred_speech_ordinal,
                }
                for recorded_dissent_update in recorded_dissent_updates
            ],
        )

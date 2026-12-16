from dataclasses import dataclass
from typing import Iterable, Optional, Sequence

from sqlalchemy import or_, text, update
from sqlmodel import Session, col, func, select

from database.sitting import Sitting
from exceptions import HansardWriteCheckError
from utils.text import TextChange


@dataclass(frozen=True)
class SittingDateRow:
    id: int
    sitting_date: str
    parlement_no: Optional[int]
    volume_no: Optional[int]


@dataclass(frozen=True)
class SittingNumberRow:
    id: int
    sitting_date: str
    session_no: Optional[int]
    sitting_no: Optional[int]
    markdown_content: Optional[str]


@dataclass(frozen=True)
class SittingMarkdownRow:
    id: int
    markdown_content: str


@dataclass(frozen=True)
class SittingDateMarkdownRow:
    sitting_date: str
    markdown_content: str


@dataclass(frozen=True)
class SittingDateSectionsRow:
    sitting_date: str
    sections: str


@dataclass(frozen=True)
class SittingDateA2bRow:
    sitting_date: str
    a2b: str


@dataclass(frozen=True)
class SittingCopyRow:
    sections: Optional[str]
    html_full_content: Optional[str]


@dataclass(frozen=True)
class SittingAttendanceTextRow:
    id: int
    sitting_date: str
    parlement_no: Optional[int]
    volume_no: Optional[int]
    markdown_content: Optional[str]
    attendance_list: Optional[str]


@dataclass(frozen=True)
class SittingFileListRow:
    id: int
    annexures: Optional[str]
    vernaculars: Optional[str]


@dataclass(frozen=True)
class SittingLeaveTextRow:
    id: int
    sitting_date: str
    parlement_no: Optional[int]
    volume_no: Optional[int]
    markdown_content: Optional[str]
    attendance_list: Optional[str]
    ptba_list: Optional[str]
    ptba_from: Optional[str]
    ptba_to: Optional[str]


_STREAM_BATCH = 50


class CRUDSitting:
    def __init__(self, session: Session):
        self.session = session

    def create_many(self, sittings: list[Sitting]) -> None:
        self.session.add_all(sittings)
        self.session.commit()

    def add_many(self, sittings: list[Sitting]) -> None:
        self.session.add_all(sittings)
        self.session.flush()

    def update(self, sitting: Sitting) -> None:
        self.session.add(sitting)
        self.session.flush()

    def get_all(self) -> list[Sitting]:
        statement = select(Sitting)
        return list(self.session.exec(statement).all())

    def get_ids_by_html_full_content_substrings(
        self, substrings: Sequence[str]
    ) -> list[int]:
        statement = (
            select(col(Sitting.id))
            .where(
                or_(
                    *[
                        func.strpos(Sitting.html_full_content, substring) > 0
                        for substring in substrings
                    ]
                )
            )
            .order_by(col(Sitting.id))
        )
        return list(self.session.exec(statement).all())

    def get_by_ids(self, sitting_ids: list[int]) -> list[Sitting]:
        statement = (
            select(Sitting)
            .where(col(Sitting.id).in_(sitting_ids))
            .order_by(col(Sitting.id))
        )
        return list(self.session.exec(statement).all())

    def get_by_sitting_dates(self, sitting_dates: list[str]) -> list[Sitting]:
        statement = select(Sitting).where(col(Sitting.sitting_date).in_(sitting_dates))
        return list(self.session.exec(statement).all())

    def get_by_html_full_content_null_and_sections_null(self) -> list[Sitting]:
        statement = (
            select(Sitting)
            .where(Sitting.html_full_content.is_(None))
            .where(Sitting.sections.is_(None))
        )
        return list(self.session.exec(statement).all())

    def get_all_sitting_dates(self) -> set[str]:
        statement = select(Sitting.sitting_date)
        return set(self.session.exec(statement).all())

    def get_max_parlement_no(self) -> Optional[int]:
        statement = select(func.max(Sitting.parlement_no))
        return self.session.exec(statement).one()

    def get_date_markdown_rows_by_sitting_dates_and_markdown_content_not_null(
        self, sitting_dates: list[str]
    ) -> list[SittingDateMarkdownRow]:
        statement = (
            select(Sitting.sitting_date, Sitting.markdown_content)
            .where(col(Sitting.sitting_date).in_(sitting_dates))
            .where(Sitting.markdown_content.is_not(None))
        )
        return [
            SittingDateMarkdownRow(*row) for row in self.session.exec(statement).all()
        ]

    def get_date_a2b_rows_by_a2b_not_null(self) -> list[SittingDateA2bRow]:
        statement = select(Sitting.sitting_date, Sitting.a2b).where(
            Sitting.a2b.is_not(None)
        )
        return [SittingDateA2bRow(*row) for row in self.session.exec(statement).all()]

    def get_date_sections_rows_by_sitting_dates_and_sections_not_null(
        self, sitting_dates: list[str]
    ) -> list[SittingDateSectionsRow]:
        statement = (
            select(Sitting.sitting_date, Sitting.sections)
            .where(col(Sitting.sitting_date).in_(sitting_dates))
            .where(Sitting.sections.is_not(None))
        )
        return [
            SittingDateSectionsRow(*row) for row in self.session.exec(statement).all()
        ]

    def get_copy_row_by_sitting_date(
        self, sitting_date: str
    ) -> Optional[SittingCopyRow]:
        statement = select(Sitting.sections, Sitting.html_full_content).where(
            Sitting.sitting_date == sitting_date
        )
        return next(
            (SittingCopyRow(*row) for row in self.session.exec(statement).all()),
            None,
        )

    def get_attendance_text_rows_by_sitting_dates(
        self, sitting_dates: list[str]
    ) -> list[SittingAttendanceTextRow]:
        statement = select(
            Sitting.id,
            Sitting.sitting_date,
            Sitting.parlement_no,
            Sitting.volume_no,
            Sitting.markdown_content,
            Sitting.attendance_list,
        ).where(col(Sitting.sitting_date).in_(sitting_dates))
        return [
            SittingAttendanceTextRow(*row) for row in self.session.exec(statement).all()
        ]

    def get_attendance_text_rows_by_ids(
        self, sitting_ids: list[int]
    ) -> list[SittingAttendanceTextRow]:
        statement = select(
            Sitting.id,
            Sitting.sitting_date,
            Sitting.parlement_no,
            Sitting.volume_no,
            Sitting.markdown_content,
            Sitting.attendance_list,
        ).where(col(Sitting.id).in_(sitting_ids))
        return [
            SittingAttendanceTextRow(*row) for row in self.session.exec(statement).all()
        ]

    def get_leave_text_rows_by_ids(
        self, sitting_ids: list[int]
    ) -> list[SittingLeaveTextRow]:
        statement = select(
            Sitting.id,
            Sitting.sitting_date,
            Sitting.parlement_no,
            Sitting.volume_no,
            Sitting.markdown_content,
            Sitting.attendance_list,
            Sitting.ptba_list,
            Sitting.ptba_from,
            Sitting.ptba_to,
        ).where(col(Sitting.id).in_(sitting_ids))
        return [SittingLeaveTextRow(*row) for row in self.session.exec(statement).all()]

    def get_date_rows(self) -> list[SittingDateRow]:
        statement = select(
            Sitting.id, Sitting.sitting_date, Sitting.parlement_no, Sitting.volume_no
        )
        return [SittingDateRow(*row) for row in self.session.exec(statement).all()]

    def get_number_rows(self) -> Iterable[SittingNumberRow]:
        statement = (
            select(
                Sitting.id,
                Sitting.sitting_date,
                Sitting.session_no,
                Sitting.sitting_no,
                Sitting.markdown_content,
            )
            .order_by(Sitting.id)
            .execution_options(yield_per=_STREAM_BATCH)
        )
        return (SittingNumberRow(*row) for row in self.session.exec(statement))

    def get_markdown_rows_by_markdown_content_regex(
        self, pattern: str
    ) -> list[SittingMarkdownRow]:
        statement = (
            select(Sitting.id, Sitting.markdown_content)
            .where(col(Sitting.markdown_content).regexp_match(pattern))
            .order_by(Sitting.id)
        )
        return [SittingMarkdownRow(*row) for row in self.session.exec(statement).all()]

    def set_markdown_contents_bulk_by_markdown_content(
        self, text_changes: list[TextChange]
    ) -> int:
        if not text_changes:
            return 0

        # NOTE: a row whose markdown is no longer the before text is left alone and not counted.
        update_result = self.session.execute(
            text(
                "UPDATE sitting SET markdown_content = v.after "
                "FROM UNNEST(CAST(:ids AS integer[]), CAST(:befores AS text[]), CAST(:afters AS text[])) AS v(id, before, after) "
                "WHERE sitting.id = v.id AND sitting.markdown_content = v.before"
            ),
            {
                "ids": [text_change.id for text_change in text_changes],
                "befores": [text_change.before for text_change in text_changes],
                "afters": [text_change.after for text_change in text_changes],
            },
        )

        return update_result.rowcount

    def set_session_numbers_bulk(
        self, sitting_id_to_session_number: dict[int, int]
    ) -> int:
        if not sitting_id_to_session_number:
            return 0

        update_result = self.session.execute(
            text(
                "UPDATE sitting SET session_no = v.session_no "
                "FROM UNNEST(:ids, :session_numbers) AS v(id, session_no) "
                "WHERE sitting.id = v.id"
            ),
            {
                "ids": list(sitting_id_to_session_number.keys()),
                "session_numbers": list(sitting_id_to_session_number.values()),
            },
        )

        return update_result.rowcount

    def set_sitting_numbers_bulk(
        self, sitting_id_to_sitting_number: dict[int, int]
    ) -> int:
        if not sitting_id_to_sitting_number:
            return 0

        update_result = self.session.execute(
            text(
                "UPDATE sitting SET sitting_no = v.sitting_no "
                "FROM UNNEST(:ids, :sitting_numbers) AS v(id, sitting_no) "
                "WHERE sitting.id = v.id"
            ),
            {
                "ids": list(sitting_id_to_sitting_number.keys()),
                "sitting_numbers": list(sitting_id_to_sitting_number.values()),
            },
        )

        return update_result.rowcount

    def get_ids_by_annexures_or_vernaculars_not_null(self) -> list[int]:
        statement = (
            select(Sitting.id)
            .where(
                or_(
                    col(Sitting.annexures).is_not(None),
                    col(Sitting.vernaculars).is_not(None),
                )
            )
            .order_by(Sitting.id)
        )
        return list(self.session.exec(statement).all())

    def get_file_list_rows_by_ids(
        self, sitting_ids: list[int]
    ) -> list[SittingFileListRow]:
        statement = (
            select(Sitting.id, Sitting.annexures, Sitting.vernaculars)
            .where(col(Sitting.id).in_(sitting_ids))
            .order_by(Sitting.id)
        )
        return [SittingFileListRow(*row) for row in self.session.exec(statement).all()]

    def set_vernaculars_by_id_and_vernaculars(
        self, sitting_id: int, expected_vernaculars: str, vernaculars: str
    ) -> None:
        statement = (
            update(Sitting)
            .where(col(Sitting.id) == sitting_id)
            .where(col(Sitting.vernaculars) == expected_vernaculars)
            .values(vernaculars=vernaculars)
            .returning(col(Sitting.id))
        )
        update_result = self.session.execute(statement)

        if len(update_result.all()) != 1:
            raise HansardWriteCheckError(
                f"Sitting {sitting_id} no longer holds the vernacular list read"
            )

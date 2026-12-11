from dataclasses import dataclass
from datetime import date, datetime
from typing import Optional

from sqlalchemy import update
from sqlmodel import Session, col, func, select

from database.minutes import Minutes
from enums import MinutesFileFormat, MinutesIndexSource, MinutesStatus
from exceptions import HansardWriteCheckError


@dataclass(frozen=True)
class MinutesTextRow:
    id: int
    sitting_date: date
    extracted_text: str


@dataclass(frozen=True)
class MinutesDateRow:
    id: int
    sitting_date: date


@dataclass(frozen=True)
class MinutesFileRow:
    sitting_date: date
    file_url: str
    file_format: MinutesFileFormat
    size_bytes: int


@dataclass(frozen=True)
class MinutesListingRow:
    sitting_date: date
    file_url: str
    fetched_at: Optional[datetime]


class CRUDMinutes:
    def __init__(self, session: Session):
        self.session = session

    def add_many(self, minutes_rows: list[Minutes]) -> None:
        self.session.add_all(minutes_rows)
        self.session.flush()

    def get_by_sitting_dates(self, sitting_dates: list[date]) -> list[Minutes]:
        statement = (
            select(Minutes)
            .where(col(Minutes.sitting_date).in_(sitting_dates))
            .order_by(col(Minutes.sitting_date))
        )
        return list(self.session.exec(statement).all())

    def get_by_ids(self, minutes_ids: list[int]) -> list[Minutes]:
        statement = (
            select(Minutes)
            .where(col(Minutes.id).in_(minutes_ids))
            .order_by(col(Minutes.id))
            .execution_options(populate_existing=True)
        )
        return list(self.session.exec(statement).all())

    def get_text_rows_by_ids_and_extracted_text_not_null(
        self, minutes_ids: list[int]
    ) -> list[MinutesTextRow]:
        statement = (
            select(Minutes.id, Minutes.sitting_date, Minutes.extracted_text)
            .where(col(Minutes.id).in_(minutes_ids))
            .where(col(Minutes.extracted_text).is_not(None))
            .order_by(col(Minutes.sitting_date))
        )
        return [MinutesTextRow(*row) for row in self.session.exec(statement).all()]

    def get_date_rows_by_extracted_text_not_null(self) -> list[MinutesDateRow]:
        statement = (
            select(Minutes.id, Minutes.sitting_date)
            .where(col(Minutes.extracted_text).is_not(None))
            .order_by(col(Minutes.sitting_date))
        )
        return [MinutesDateRow(*row) for row in self.session.exec(statement).all()]

    def get_file_rows_by_file_url_not_null_and_file_format_not_null_and_size_bytes_not_null(
        self,
    ) -> list[MinutesFileRow]:
        statement = (
            select(
                col(Minutes.sitting_date),
                col(Minutes.file_url),
                col(Minutes.file_format),
                col(Minutes.size_bytes),
            )
            .where(col(Minutes.file_url).is_not(None))
            .where(col(Minutes.file_format).is_not(None))
            .where(col(Minutes.size_bytes).is_not(None))
            .order_by(col(Minutes.id))
        )
        return [
            MinutesFileRow(sitting_date, file_url, file_format, size_bytes)
            for sitting_date, file_url, file_format, size_bytes in self.session.exec(
                statement
            ).all()
            if file_url is not None
            and file_format is not None
            and size_bytes is not None
        ]

    def get_sha256_by_sitting_date(self, sitting_date: date) -> Optional[str]:
        statement = select(col(Minutes.sha256)).where(
            col(Minutes.sitting_date) == sitting_date
        )
        return self.session.exec(statement).first()

    def get_listing_rows_by_file_url_not_null(self) -> list[MinutesListingRow]:
        statement = (
            select(
                col(Minutes.sitting_date),
                col(Minutes.file_url),
                col(Minutes.fetched_at),
            )
            .where(col(Minutes.file_url).is_not(None))
            .order_by(col(Minutes.sitting_date))
        )
        return [
            MinutesListingRow(sitting_date, file_url, fetched_at)
            for sitting_date, file_url, fetched_at in self.session.exec(statement).all()
            if file_url is not None
        ]

    def get_by_sitting_date_from_and_extracted_text_not_null(
        self, sitting_date_from: date
    ) -> list[Minutes]:
        statement = (
            select(Minutes)
            .where(col(Minutes.sitting_date) >= sitting_date_from)
            .where(col(Minutes.extracted_text).is_not(None))
            .order_by(col(Minutes.sitting_date))
        )
        return list(self.session.exec(statement).all())

    def get_by_statuses(self, statuses: list[MinutesStatus]) -> list[Minutes]:
        statement = (
            select(Minutes)
            .where(col(Minutes.status).in_(statuses))
            .order_by(col(Minutes.sitting_date))
        )
        return list(self.session.exec(statement).all())

    def get_min_sitting_date_by_index_source(
        self, index_source: MinutesIndexSource
    ) -> Optional[date]:
        statement = select(func.min(Minutes.sitting_date)).where(
            col(Minutes.index_source) == index_source
        )
        return self.session.exec(statement).one()

    def update_by_id_and_status(
        self,
        minutes_id: int,
        expected_status: MinutesStatus,
        status: MinutesStatus,
        index_source: MinutesIndexSource,
        index_capture_id: Optional[int],
        printed_label: Optional[str],
        printed_parliament: Optional[str],
        file_url: str,
        file_format: MinutesFileFormat,
        status_note: Optional[str],
    ) -> None:
        statement = (
            update(Minutes)
            .where(col(Minutes.id) == minutes_id)
            .where(col(Minutes.status) == expected_status)
            .values(
                status=status,
                index_source=index_source,
                index_capture_id=index_capture_id,
                printed_label=printed_label,
                printed_parliament=printed_parliament,
                file_url=file_url,
                file_format=file_format,
                status_note=status_note,
            )
        )
        update_result = self.session.execute(statement)

        if update_result.rowcount != 1:
            raise HansardWriteCheckError(
                f"Minutes {minutes_id} is no longer {expected_status}"
            )

    def set_file_url_by_id_and_file_url(
        self, minutes_id: int, expected_file_url: str, file_url: str
    ) -> None:
        statement = (
            update(Minutes)
            .where(col(Minutes.id) == minutes_id)
            .where(col(Minutes.file_url) == expected_file_url)
            .values(file_url=file_url)
            .returning(col(Minutes.id))
        )
        update_result = self.session.execute(statement)

        if len(update_result.all()) != 1:
            raise HansardWriteCheckError(
                f"Minutes {minutes_id} no longer holds {expected_file_url}"
            )

    def set_status_by_id_and_status(
        self,
        minutes_id: int,
        expected_status: MinutesStatus,
        status: MinutesStatus,
        status_note: Optional[str],
    ) -> None:
        statement = (
            update(Minutes)
            .where(col(Minutes.id) == minutes_id)
            .where(col(Minutes.status) == expected_status)
            .values(status=status, status_note=status_note)
        )
        update_result = self.session.execute(statement)

        if update_result.rowcount != 1:
            raise HansardWriteCheckError(
                f"Minutes {minutes_id} is no longer {expected_status}"
            )

    def set_file_by_id_and_status(
        self,
        minutes_id: int,
        expected_status: MinutesStatus,
        status: MinutesStatus,
        status_note: Optional[str],
        file_format: Optional[MinutesFileFormat],
        archive_timestamp: Optional[str],
        sha256: str,
        size_bytes: int,
        file_bytes: Optional[bytes],
        fetched_at: datetime,
        extracted_text: Optional[str],
    ) -> None:
        statement = (
            update(Minutes)
            .where(col(Minutes.id) == minutes_id)
            .where(col(Minutes.status) == expected_status)
            .values(
                status=status,
                status_note=status_note,
                file_format=file_format,
                archive_timestamp=archive_timestamp,
                sha256=sha256,
                size_bytes=size_bytes,
                file_bytes=file_bytes,
                fetched_at=fetched_at,
                extracted_text=extracted_text,
            )
        )
        update_result = self.session.execute(statement)

        if update_result.rowcount != 1:
            raise HansardWriteCheckError(
                f"Minutes {minutes_id} is no longer {expected_status}"
            )

    def update_file_by_id_and_sha256(
        self,
        minutes_id: int,
        expected_sha256: str,
        file_url: str,
        file_format: MinutesFileFormat,
        archive_timestamp: Optional[str],
        sha256: str,
        size_bytes: int,
        file_bytes: bytes,
        fetched_at: datetime,
        extracted_text: str,
    ) -> None:
        statement = (
            update(Minutes)
            .where(col(Minutes.id) == minutes_id)
            .where(col(Minutes.sha256) == expected_sha256)
            .values(
                file_url=file_url,
                file_format=file_format,
                archive_timestamp=archive_timestamp,
                sha256=sha256,
                size_bytes=size_bytes,
                file_bytes=file_bytes,
                fetched_at=fetched_at,
                extracted_text=extracted_text,
            )
            .returning(col(Minutes.id))
        )
        update_result = self.session.execute(statement)

        if len(update_result.all()) != 1:
            raise HansardWriteCheckError(
                f"Minutes {minutes_id} no longer holds the file {expected_sha256}"
            )

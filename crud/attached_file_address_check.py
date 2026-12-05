from dataclasses import dataclass
from datetime import datetime

from sqlmodel import Session, col, select

from database.attached_file_address_check import AttachedFileAddressCheck


@dataclass(frozen=True)
class AttachedFileAddressCheckKeyRow:
    download_value: str
    checked_at: datetime


class CRUDAttachedFileAddressCheck:
    def __init__(self, session: Session):
        self.session = session

    def add_many(self, address_checks: list[AttachedFileAddressCheck]) -> None:
        self.session.add_all(address_checks)
        self.session.flush()

    def get_key_rows_by_download_values(
        self, download_values: list[str]
    ) -> list[AttachedFileAddressCheckKeyRow]:
        statement = select(
            AttachedFileAddressCheck.download_value,
            AttachedFileAddressCheck.checked_at,
        ).where(col(AttachedFileAddressCheck.download_value).in_(download_values))
        return [
            AttachedFileAddressCheckKeyRow(*row)
            for row in self.session.exec(statement).all()
        ]

    def get_latest_by_download_values(
        self, download_values: list[str]
    ) -> list[AttachedFileAddressCheck]:
        statement = (
            select(AttachedFileAddressCheck)
            .where(col(AttachedFileAddressCheck.download_value).in_(download_values))
            .distinct(col(AttachedFileAddressCheck.download_value))
            .order_by(
                col(AttachedFileAddressCheck.download_value),
                col(AttachedFileAddressCheck.checked_at).desc(),
            )
        )
        return list(self.session.exec(statement).all())

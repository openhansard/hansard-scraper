from datetime import datetime
from typing import Optional

from sqlalchemy import Column, DateTime, UniqueConstraint
from sqlmodel import Field, SQLModel

from enums import AttachedFileAddressFinding


class AttachedFileAddressCheck(SQLModel, table=True):
    __tablename__ = "attached_file_address_check"
    __table_args__ = (
        UniqueConstraint(
            "download_value",
            "checked_at",
            name="uq_attached_file_address_check_download_value_checked_at",
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)

    download_value: str
    status_code: Optional[int] = None
    content_type: Optional[str] = None
    content_disposition: Optional[str] = None

    checked_at: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False)
    )

    is_body_empty: bool
    finding: AttachedFileAddressFinding

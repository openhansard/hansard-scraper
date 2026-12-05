from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict

from enums import AttachedFileAddressFinding


class PlannedAttachedFileAddressCheck(BaseModel):
    model_config = ConfigDict(frozen=True)

    download_value: str
    status_code: int
    content_type: Optional[str]
    content_disposition: Optional[str]
    checked_at: datetime
    is_body_empty: bool
    finding: AttachedFileAddressFinding


class AttachedFileAddressCheckPlan(BaseModel):
    model_config = ConfigDict(frozen=True)

    address_checks: list[PlannedAttachedFileAddressCheck]
    left_out_values: list[str]

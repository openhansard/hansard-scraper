from typing import Optional

from pydantic import BaseModel, ConfigDict, RootModel


class HandKeptPassedBill(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    report_id: str
    title: str
    third_reading_report_id: Optional[str] = None
    printed_line: Optional[str] = None
    sso_code: Optional[str] = None
    ordinal: Optional[int] = None
    act_number: Optional[str] = None
    reason: str


class HandKeptPassedBills(RootModel[list[HandKeptPassedBill]]):
    model_config = ConfigDict(frozen=True)

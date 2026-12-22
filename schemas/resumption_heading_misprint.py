from datetime import date

from pydantic import BaseModel, ConfigDict, RootModel


class ResumptionHeadingMisprint(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    report_id: str
    printed_heading: str
    corrected_date: date
    reason: str


class ResumptionHeadingMisprints(RootModel[list[ResumptionHeadingMisprint]]):
    model_config = ConfigDict(frozen=True)

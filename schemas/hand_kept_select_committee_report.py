from pydantic import BaseModel, ConfigDict, RootModel


class HandKeptSelectCommitteeReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    select_committee_report_id: int
    bill_title: str
    bill_first_report_id: str
    reason: str


class HandKeptSelectCommitteeReports(RootModel[list[HandKeptSelectCommitteeReport]]):
    model_config = ConfigDict(frozen=True)

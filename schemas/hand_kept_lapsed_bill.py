from pydantic import BaseModel, ConfigDict, RootModel


class HandKeptLapsedBill(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    lapsed_first_report_id: str
    lapsed_title: str
    passed_first_report_id: str
    passed_title: str
    reason: str


class HandKeptLapsedBills(RootModel[list[HandKeptLapsedBill]]):
    model_config = ConfigDict(frozen=True)

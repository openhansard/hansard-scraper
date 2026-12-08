from pydantic import BaseModel, ConfigDict, RootModel


class HandKeptBudgetDebate(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    report_id: str
    bill_report_id: str
    paper: str
    financial_year: str
    reason: str


class HandKeptBudgetDebates(RootModel[list[HandKeptBudgetDebate]]):
    model_config = ConfigDict(frozen=True)

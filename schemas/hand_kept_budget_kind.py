from typing import Optional

from pydantic import BaseModel, ConfigDict, RootModel

from enums import BudgetReportKind


class HandKeptBudgetKind(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    sprs_report_id: str
    # NOTE: null means a supplementary vote, which gets no row
    kind: Optional[BudgetReportKind]
    reason: str


class HandKeptBudgetKinds(RootModel[list[HandKeptBudgetKind]]):
    model_config = ConfigDict(frozen=True)

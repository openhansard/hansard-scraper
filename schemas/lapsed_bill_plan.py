from typing import Optional

from pydantic import BaseModel, ConfigDict


class PlannedLapsedBillLink(BaseModel):
    model_config = ConfigDict(frozen=True)

    lapsed_bill_id: int
    passed_bill_id: int
    stored_passed_bill_id: Optional[int]


class LapsedBillPlan(BaseModel):
    model_config = ConfigDict(frozen=True)

    links: list[PlannedLapsedBillLink]
    unlisted_bill_ids: list[int]

from datetime import date
from typing import Optional

from pydantic import BaseModel, ConfigDict, RootModel

from enums import BillReviewItemKind


class BillReviewRuling(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: BillReviewItemKind
    report_id: Optional[str] = None
    sso_code: Optional[str] = None
    ordinal: Optional[int] = None
    series_year: Optional[int] = None
    ruling_date: date
    ruling: str


class BillReviewRulings(RootModel[list[BillReviewRuling]]):
    model_config = ConfigDict(frozen=True)

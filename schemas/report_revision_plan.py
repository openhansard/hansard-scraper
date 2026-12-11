from pydantic import BaseModel, ConfigDict

from enums import ReportRevisionHoldReason
from schemas.fresh_parse_plan import ReportFreshParsePlan


class ReportRevision(BaseModel):
    model_config = ConfigDict(frozen=True)

    report_id: int
    sprs_report_id: str
    report_recheck_id: int
    stored_content_hash: str
    revised_content_hash: str
    is_return_to_first_fetch: bool
    fresh_parse_plan: ReportFreshParsePlan


class HeldRevision(BaseModel):
    model_config = ConfigDict(frozen=True)

    report_id: int
    sprs_report_id: str
    reason: ReportRevisionHoldReason


class ReportRevisionPlan(BaseModel):
    model_config = ConfigDict(frozen=True)

    revisions: tuple[ReportRevision, ...]
    held_revisions: tuple[HeldRevision, ...]
    applied_sprs_report_ids: tuple[str, ...]

from pydantic import BaseModel, ConfigDict


class ReportRemoval(BaseModel):
    model_config = ConfigDict(frozen=True)

    report_id: str
    id: int
    kept_report_id: str
    kept_id: int
    kept_report_sha256: str
    speech_count: int
    asker_count: int
    asker_repeat_ids: list[int]
    participant_count: int
    picture_count: int
    question_state_count: int
    put_to_count: int
    link_ids: list[int]
    bill_report_count: int
    removed_only_bill_ids: list[int]
    bill_id_to_moved_key: dict[int, str]
    deleted_key_bill_ids: list[int]
    bill_assent_count: int
    put_forward_count: int
    bill_report_speaker_count: int
    bill_stage_line_count: int
    budget_report_count: int
    budget_line_count: int
    pointer_count: int
    division_count: int
    party_count_count: int
    minutes_division_count: int
    division_vote_count: int
    sitting_date: str


class ExcludedReportPlan(BaseModel):
    model_config = ConfigDict(frozen=True)

    removals: list[ReportRemoval]

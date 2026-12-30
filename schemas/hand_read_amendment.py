from typing import Optional

from pydantic import BaseModel, ConfigDict, RootModel, model_validator

from enums import AmendmentOutcome, AmendmentTarget, PutForwardRule


class HandReadAmendmentKey(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    sprs_report_id: str
    ordinal: int
    change_number: int


class HandReadAmendment(HandReadAmendmentKey):
    target: AmendmentTarget
    target_motion: Optional[str] = None
    printed_text: Optional[str] = None
    outcome: AmendmentOutcome
    outcome_text: Optional[str] = None
    outcome_sprs_report_id: Optional[str] = None
    outcome_ordinal: Optional[int] = None
    implied_outcome: Optional[AmendmentOutcome] = None
    implied_outcome_text: Optional[str] = None
    implied_outcome_ordinal: Optional[int] = None
    motion_sprs_report_id: Optional[str] = None
    motion_ordinal: Optional[int] = None
    printed_name: Optional[str] = None
    rule: Optional[PutForwardRule] = None
    on_behalf_of: Optional[str] = None
    also_named: tuple[str, ...] = ()
    speaker_name: Optional[str] = None
    speaker_parliament_number: Optional[int] = None
    amends: Optional[HandReadAmendmentKey] = None

    @model_validator(mode="after")
    def _validate_groups_are_whole(self) -> "HandReadAmendment":
        for group in (
            (self.outcome_text, self.outcome_sprs_report_id, self.outcome_ordinal),
            (
                self.implied_outcome,
                self.implied_outcome_text,
                self.implied_outcome_ordinal,
            ),
            (self.motion_sprs_report_id, self.motion_ordinal),
            (self.printed_name, self.rule),
        ):
            if len({value is None for value in group}) > 1:
                raise ValueError(
                    "an outcome, an implied outcome, a motion and a mover are each given whole or left out"
                )
        return self


class HandReadAmendments(RootModel[list[HandReadAmendment]]):
    model_config = ConfigDict(frozen=True)

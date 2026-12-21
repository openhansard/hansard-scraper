from typing import Optional

from pydantic import BaseModel, ConfigDict, RootModel, model_validator

from enums import PutForwardKind, PutForwardRole


class HandKeptPutForward(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    sprs_report_id: str
    kind: PutForwardKind
    role: PutForwardRole
    ordinal: int
    extract: Optional[str] = None
    printed_name: Optional[str] = None
    speaker_name: Optional[str] = None
    speaker_parliament_number: Optional[int] = None
    reason: str

    @model_validator(mode="after")
    def _validate_one_kind_of_entry(self) -> "HandKeptPutForward":
        is_petition = self.extract is not None
        is_link = self.printed_name is not None and self.speaker_name is not None
        if is_petition == is_link:
            raise ValueError(
                "an entry holds an extract, or a printed_name and a speaker_name, not both and not neither"
            )
        return self


class HandKeptPutForwards(RootModel[list[HandKeptPutForward]]):
    model_config = ConfigDict(frozen=True)

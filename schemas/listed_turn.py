from typing import Optional

from pydantic import BaseModel, ConfigDict, RootModel, model_validator


class ListedTurn(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    report_id: str
    first_words: str
    printed_label: str
    credited_speaker_name: Optional[str]
    reason: str

    @model_validator(mode="after")
    def _validate_first_words_continue_the_label(self) -> "ListedTurn":
        if not self.first_words.startswith(self.printed_label):
            raise ValueError(
                f"{self.report_id}: the first words {self.first_words!r} do not open with the label {self.printed_label!r}"
            )
        if self.first_words.removeprefix(self.printed_label).strip(" :;.-") == "":
            raise ValueError(
                f"{self.report_id}: the first words {self.first_words!r} stop at the label"
            )
        return self


class ListedTurns(RootModel[list[ListedTurn]]):
    model_config = ConfigDict(frozen=True)

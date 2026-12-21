from datetime import date
from typing import Optional, Self

from pydantic import BaseModel, ConfigDict, RootModel, model_validator

from enums import RepealedActCommencementSource


class RepealedActCommencement(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    sso_code: str
    commencement_date: date
    printed_law_number: str
    source: RepealedActCommencementSource
    history_sso_code: Optional[str]
    source_url: Optional[str]

    @model_validator(mode="after")
    def validate_source_fields(self) -> Self:
        is_history = self.source == RepealedActCommencementSource.LEGISLATIVE_HISTORY
        if is_history != (self.history_sso_code is not None):
            raise ValueError(
                f"{self.sso_code}: history_sso_code goes with LEGISLATIVE_HISTORY only"
            )
        if is_history == (self.source_url is not None):
            raise ValueError(
                f"{self.sso_code}: source_url goes with REVISED_EDITION only"
            )
        return self


class RepealedActCommencements(RootModel[list[RepealedActCommencement]]):
    model_config = ConfigDict(frozen=True)

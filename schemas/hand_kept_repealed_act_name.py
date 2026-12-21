from pydantic import BaseModel, ConfigDict, RootModel


class HandKeptRepealedActName(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    sso_code: str
    earlier_title: str
    report_id: str
    printed_text: str
    reason: str


class HandKeptRepealedActNames(RootModel[list[HandKeptRepealedActName]]):
    model_config = ConfigDict(frozen=True)

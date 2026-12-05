from pydantic import BaseModel, ConfigDict, RootModel


class SkippedScrapedSpeaker(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    parliament_number: int
    reason: str


class SkippedScrapedSpeakers(RootModel[list[SkippedScrapedSpeaker]]):
    model_config = ConfigDict(frozen=True)

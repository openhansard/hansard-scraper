from pydantic import BaseModel, ConfigDict, RootModel


class HeadOfState(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    parliament_number: int
    comments: str


class HeadsOfState(RootModel[list[HeadOfState]]):
    model_config = ConfigDict(frozen=True)

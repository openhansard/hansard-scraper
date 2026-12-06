from pydantic import BaseModel, ConfigDict


class EgazetteListingResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    url: str
    status_code: int
    content: str

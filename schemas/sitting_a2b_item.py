from typing import Optional

from pydantic import BaseModel, ConfigDict


class SittingA2bItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    bill: str
    date: Optional[str] = None

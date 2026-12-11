from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ListedMinutesFile(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    uploaded_on: datetime


class ListedMinutesRow(BaseModel):
    model_config = ConfigDict(frozen=True)

    date: datetime
    report: ListedMinutesFile


class FullMinutesIndexMeta(BaseModel):
    model_config = ConfigDict(frozen=True)

    filter_count: int


class FullMinutesIndex(BaseModel):
    model_config = ConfigDict(frozen=True)

    meta: FullMinutesIndexMeta
    data: list[ListedMinutesRow]

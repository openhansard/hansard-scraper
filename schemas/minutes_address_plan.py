from datetime import date

from pydantic import BaseModel, ConfigDict


class PlannedMinutesAddress(BaseModel):
    model_config = ConfigDict(frozen=True)

    minutes_id: int
    sitting_date: date
    replaced_file_url: str
    file_url: str


class MinutesAddressPlan(BaseModel):
    model_config = ConfigDict(frozen=True)

    moves: list[PlannedMinutesAddress]
    already_moved_count: int
    not_stored_dates: list[date]
    differing_dates: list[date]

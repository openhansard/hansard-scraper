from typing import Optional

from pydantic import BaseModel, ConfigDict

from enums import AttendanceCleanupReason


# frozen is a class keyword, not a model_config entry, so that the type checker
# knows these models are hashable and can key a dict
class AttendanceRowKey(BaseModel, frozen=True):
    model_config = ConfigDict(extra="forbid")

    sitting_date: str
    speaker_name: str
    is_present: bool


class AttendanceLocatedRowKey(AttendanceRowKey, frozen=True):
    location_name: Optional[str]


class AttendanceRemoval(AttendanceRowKey, frozen=True):
    identical_rows: int = 1
    reason: AttendanceCleanupReason


class AttendanceCorrection(AttendanceLocatedRowKey, frozen=True):
    speaker_name_after: str
    location_name_after: Optional[str]
    reason: AttendanceCleanupReason


class AttendanceSpeakerRole(AttendanceLocatedRowKey, frozen=True):
    pass


class AttendanceCleanup(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    removals: list[AttendanceRemoval]
    corrections: list[AttendanceCorrection]
    speaker_roles: list[AttendanceSpeakerRole]

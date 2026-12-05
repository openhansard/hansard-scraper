from typing import Optional

from pydantic import BaseModel, ConfigDict

from enums import AttendanceCleanupReason


class AttendanceRowKey(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    sitting_date: str
    speaker_name: str
    is_present: bool


class AttendanceLocatedRowKey(AttendanceRowKey):
    location_name: Optional[str]


class AttendanceRemoval(AttendanceRowKey):
    identical_rows: int = 1
    reason: AttendanceCleanupReason


class AttendanceCorrection(AttendanceLocatedRowKey):
    speaker_name_after: str
    location_name_after: Optional[str]
    reason: AttendanceCleanupReason


class AttendanceSpeakerRole(AttendanceLocatedRowKey):
    pass


class AttendanceCleanup(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    removals: list[AttendanceRemoval]
    corrections: list[AttendanceCorrection]
    speaker_roles: list[AttendanceSpeakerRole]

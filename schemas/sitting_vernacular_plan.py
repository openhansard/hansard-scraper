from typing import Optional

from pydantic import BaseModel, ConfigDict

from enums import AttachedFileKind


class PlannedAttachedFile(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: AttachedFileKind
    sprs_file_id: int
    printed_title: str
    download_value: Optional[str]


class PlannedSittingVernaculars(BaseModel):
    model_config = ConfigDict(frozen=True)

    sitting_id: int
    sitting_date: str
    file_name: str
    sha256: str
    stored_vernaculars: str
    vernaculars: str
    differing_list_columns: list[str]
    new_attached_files: list[PlannedAttachedFile]
    untied_pointer_count: int
    tied_pointer_count: int


class SittingVernacularPlan(BaseModel):
    model_config = ConfigDict(frozen=True)

    sittings: list[PlannedSittingVernaculars]

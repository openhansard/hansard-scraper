from pydantic import BaseModel, ConfigDict

from utils.text import TextChange


class LostCharacterPlan(BaseModel):
    model_config = ConfigDict(frozen=True)

    speech_transcripts: tuple[TextChange, ...]
    report_markdowns: tuple[TextChange, ...]
    sitting_markdowns: tuple[TextChange, ...]

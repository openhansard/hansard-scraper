from typing import Optional

from pydantic import BaseModel, ConfigDict

from schemas.hansard_topic_response import HansardTopicResponse


class HansardTopicStatusResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    status_code: int
    waf_action: Optional[str]
    cache_status: Optional[str]
    hansard_topic_response: Optional[HansardTopicResponse]

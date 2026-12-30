from pydantic import BaseModel, ConfigDict, RootModel


class ReportTitleCorrection(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    report_id: str
    stored_title: str
    parliament_title: str


class ReportTitleCorrections(RootModel[list[ReportTitleCorrection]]):
    model_config = ConfigDict(frozen=True)

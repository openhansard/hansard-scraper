from typing import Optional

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel

import database.bill  # noqa: F401 registers Bill so the foreign key resolves
import database.select_committee_report  # noqa: F401 registers SelectCommitteeReport so the foreign key resolves
from enums import SelectCommitteeLinkRule


class SelectCommitteeReportBill(SQLModel, table=True):
    __tablename__ = "select_committee_report_bill"
    __table_args__ = (
        UniqueConstraint(
            "select_committee_report_id",
            "bill_id",
            name="uq_select_committee_report_bill_report_id_bill_id",
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)

    rule: SelectCommitteeLinkRule

    select_committee_report_id: int = Field(foreign_key="select_committee_report.id")
    bill_id: int = Field(foreign_key="bill.id", index=True)

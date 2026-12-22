from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy.engine import Engine
from sqlmodel import Session, select

import scripts.apply_restored_acts as script
from crud.act import CRUDAct
from crud.act_history_entry import CRUDActHistoryEntry
from database.act import Act
from database.bill import Bill, BillReport
from enums import ActHistoryEntryKind, BillLinkSource, BillReportRole, ReportType
from exceptions import HansardHandKeptEntryError, HansardWriteCheckError
from schemas.restored_act import RestoredAct, RestoredActEntry
from tests.bill_seed import seed_bill_report, seed_repealed_act_entry
from utils.data_files import get_restored_acts

_REPORT_ID = "010_19590902_S0003_T0010"
_SITTING_DATE = datetime(1959, 9, 2)
_TITLE = "Adoption of Children Act 1939"


def _get_entry(ordinal: int, bill_report_ids: list[str]) -> RestoredActEntry:
    return RestoredActEntry(
        ordinal=ordinal,
        printed_text=f"{ordinal}. Ordinance 18 of 1939",
        printed_law_number="Ordinance 18 of 1939",
        printed_title="Adoption of Children Ordinance, 1939",
        printed_bill_number=None,
        first_reading_date=None,
        second_reading_date=None,
        third_reading_date=None,
        commencement_date=None,
        kind=ActHistoryEntryKind.ORDINANCE,
        bill_link_source=BillLinkSource.FIRST_READING_DATE if bill_report_ids else None,
        bill_report_ids=bill_report_ids,
    )


def _set_restored_acts(
    monkeypatch: pytest.MonkeyPatch, bill_report_ids: list[str], title: str = _TITLE
) -> None:
    monkeypatch.setattr(
        script,
        "get_restored_acts",
        lambda: [
            RestoredAct(
                sso_code="ACA1939",
                title=title,
                entries=[_get_entry(1, []), _get_entry(2, bill_report_ids)],
            )
        ],
    )


@pytest.fixture
def seeded_session(
    scratch_session: Session, scratch_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> Session:
    monkeypatch.setattr(script, "engine", scratch_engine)
    seed_repealed_act_entry(scratch_session, "ACA1939", f"{_TITLE} (Repealed)")
    report_id = seed_bill_report(
        scratch_session,
        _REPORT_ID,
        ReportType.BILL,
        _SITTING_DATE,
        "ADOPTION OF CHILDREN (AMENDMENT) BILL",
        [],
    )
    bill = Bill(
        title="ADOPTION OF CHILDREN (AMENDMENT) BILL",
        title_key="adoption amendment bill children of",
        first_sitting_date=_SITTING_DATE,
        last_sitting_date=_SITTING_DATE,
        is_passed=True,
    )
    scratch_session.add(bill)
    scratch_session.flush()
    assert bill.id is not None
    scratch_session.add(
        BillReport(bill_id=bill.id, report_id=report_id, role=BillReportRole.READING)
    )
    scratch_session.commit()
    return scratch_session


def test_a_dry_run_writes_nothing_and_a_commit_puts_the_act_back_marked_repealed(
    seeded_session: Session, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _set_restored_acts(monkeypatch, [_REPORT_ID])
    plan_path = tmp_path / "plan.json"

    script.apply_restored_acts(plan_path, is_commit=False)
    assert CRUDAct(seeded_session).get_rows() == []

    script.apply_restored_acts(plan_path, is_commit=True)
    seeded_session.expire_all()
    act_row = CRUDAct(seeded_session).get_rows()[0]
    bill_id = seeded_session.exec(select(Bill.id)).one()
    assert (act_row.sso_code, act_row.title) == ("ACA1939", _TITLE)
    assert act_row.repealed_act_entry_id is not None
    assert [
        (entry_row.act_id, entry_row.ordinal, entry_row.bill_id)
        for entry_row in CRUDActHistoryEntry(seeded_session).get_rows()
    ] == [(act_row.id, 1, None), (act_row.id, 2, bill_id)]


def test_a_stored_act_is_left_alone(
    seeded_session: Session, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seeded_session.add(Act(sso_code="ACA1939", title="Kept as stored"))
    seeded_session.commit()
    _set_restored_acts(monkeypatch, [_REPORT_ID])
    plan_path = tmp_path / "plan.json"

    script.apply_restored_acts(plan_path, is_commit=False)
    script.apply_restored_acts(plan_path, is_commit=True)

    seeded_session.expire_all()
    assert [act_row.title for act_row in CRUDAct(seeded_session).get_rows()] == [
        "Kept as stored"
    ]
    assert CRUDActHistoryEntry(seeded_session).get_rows() == []


def test_a_report_no_bill_holds_is_refused(
    seeded_session: Session, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _set_restored_acts(monkeypatch, [_REPORT_ID, "no-such-report"])

    with pytest.raises(HansardHandKeptEntryError, match="1 of them held by no Bill"):
        script.apply_restored_acts(tmp_path / "plan.json", is_commit=False)


def test_a_title_the_listing_does_not_print_is_refused(
    seeded_session: Session, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _set_restored_acts(monkeypatch, [_REPORT_ID], title="Another Act 1939")

    with pytest.raises(HansardHandKeptEntryError, match="the listing prints"):
        script.apply_restored_acts(tmp_path / "plan.json", is_commit=False)


def test_a_commit_refuses_a_plan_that_changed_since_the_dry_run(
    seeded_session: Session, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    plan_path = tmp_path / "plan.json"
    _set_restored_acts(monkeypatch, [])
    script.apply_restored_acts(plan_path, is_commit=False)
    _set_restored_acts(monkeypatch, [_REPORT_ID])

    with pytest.raises(HansardWriteCheckError, match="differs from the reviewed plan"):
        script.apply_restored_acts(plan_path, is_commit=True)


def test_the_tracked_file_lists_each_act_once_with_its_entries_in_order() -> None:
    restored_acts = get_restored_acts()

    sso_codes = [restored_act.sso_code for restored_act in restored_acts]
    assert sso_codes == sorted(set(sso_codes))
    assert all(
        [entry.ordinal for entry in restored_act.entries]
        == list(range(1, len(restored_act.entries) + 1))
        for restored_act in restored_acts
    )

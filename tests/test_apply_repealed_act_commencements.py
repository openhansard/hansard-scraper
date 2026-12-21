from datetime import date

import pytest
from pydantic import ValidationError
from sqlalchemy.engine import Engine
from sqlmodel import Session

import scripts.apply_repealed_act_commencements as script
from crud.repealed_act_entry import CRUDRepealedActEntry
from database.act import Act, ActHistoryEntry
from enums import ActHistoryEntryKind, RepealedActCommencementSource
from exceptions import HansardRepealedActCommencementError
from schemas.repealed_act_commencement import RepealedActCommencement
from tests.bill_seed import seed_repealed_act_entry
from utils.data_files import get_repealed_act_commencements

_LAW_NUMBER = "Act 8 of 1991"
_COMMENCEMENT_DATE = date(1992, 2, 1)
_EDITION_URL = "https://web.archive.org/web/20240724232220/https://sso/AA1963"
_HISTORY_COMMENCEMENT = RepealedActCommencement(
    sso_code="RPA1991",
    commencement_date=_COMMENCEMENT_DATE,
    printed_law_number=_LAW_NUMBER,
    source=RepealedActCommencementSource.LEGISLATIVE_HISTORY,
    history_sso_code="RPA2007",
    source_url=None,
)
_EDITION_COMMENCEMENT = RepealedActCommencement(
    sso_code="AA1963",
    commencement_date=date(1963, 12, 13),
    printed_law_number="Ordinance 14 of 1963",
    source=RepealedActCommencementSource.REVISED_EDITION,
    history_sso_code=None,
    source_url=_EDITION_URL,
)


def _seed_history(session: Session) -> None:
    act = Act(sso_code="RPA2007", title="Radiation Protection Act 2007")
    session.add(act)
    session.flush()
    assert act.id is not None
    session.add(
        ActHistoryEntry(
            act_id=act.id,
            ordinal=1,
            printed_text="",
            printed_law_number=_LAW_NUMBER,
            printed_title="Radiation Protection Act, 1991",
            commencement_date=_COMMENCEMENT_DATE,
            kind=ActHistoryEntryKind.ACT,
        )
    )
    session.commit()


def _set_commencements(
    monkeypatch: pytest.MonkeyPatch, commencements: list[RepealedActCommencement]
) -> None:
    monkeypatch.setattr(script, "get_repealed_act_commencements", lambda: commencements)


def _get_sso_code_to_date(session: Session) -> dict[str, date | None]:
    session.expire_all()
    return {
        row.sso_code: row.commencement_date
        for row in CRUDRepealedActEntry(session).get_commencement_rows()
    }


@pytest.fixture
def seeded_session(
    scratch_session: Session, scratch_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> Session:
    monkeypatch.setattr(script, "engine", scratch_engine)
    seed_repealed_act_entry(scratch_session, "AA1963", "Accountants Act (Repealed)")
    seed_repealed_act_entry(
        scratch_session, "RPA1991", "Radiation Protection Act (Repealed)"
    )
    seed_repealed_act_entry(
        scratch_session, "CEA1973", "Creche Establishments Act (Repealed)"
    )
    _seed_history(scratch_session)
    return scratch_session


def test_a_dry_run_writes_nothing_and_a_commit_stores_the_listed_dates(
    seeded_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_commencements(monkeypatch, [_HISTORY_COMMENCEMENT, _EDITION_COMMENCEMENT])

    script.apply_repealed_act_commencements(is_commit=False)

    assert set(_get_sso_code_to_date(seeded_session).values()) == {None}

    script.apply_repealed_act_commencements(is_commit=True)

    assert _get_sso_code_to_date(seeded_session) == {
        "AA1963": date(1963, 12, 13),
        "RPA1991": _COMMENCEMENT_DATE,
        "CEA1973": None,
    }


def test_a_date_dropped_from_the_list_is_cleared(
    seeded_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_commencements(monkeypatch, [_EDITION_COMMENCEMENT])
    script.apply_repealed_act_commencements(is_commit=True)
    _set_commencements(monkeypatch, [])

    script.apply_repealed_act_commencements(is_commit=True)

    assert set(_get_sso_code_to_date(seeded_session).values()) == {None}


@pytest.mark.parametrize(
    "commencements",
    [
        [
            _HISTORY_COMMENCEMENT.model_copy(
                update={"commencement_date": date(1992, 1, 1)}
            )
        ],
        [_EDITION_COMMENCEMENT, _EDITION_COMMENCEMENT],
        [_EDITION_COMMENCEMENT.model_copy(update={"sso_code": "ZZ1900"})],
    ],
    ids=["history gives another date", "listed twice", "no stored entry"],
)
def test_a_list_the_stored_rows_do_not_support_is_refused(
    seeded_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    commencements: list[RepealedActCommencement],
) -> None:
    _set_commencements(monkeypatch, commencements)

    with pytest.raises(HansardRepealedActCommencementError):
        script.apply_repealed_act_commencements(is_commit=True)

    assert set(_get_sso_code_to_date(seeded_session).values()) == {None}


def test_a_source_without_its_evidence_is_refused() -> None:
    with pytest.raises(ValidationError):
        RepealedActCommencement(
            sso_code="AA1963",
            commencement_date=date(1963, 12, 13),
            printed_law_number="Ordinance 14 of 1963",
            source=RepealedActCommencementSource.REVISED_EDITION,
            history_sso_code=None,
            source_url=None,
        )


def test_the_data_file_leaves_out_acts_whose_archived_edition_gives_no_date() -> None:
    sso_code_to_date = {
        commencement.sso_code: commencement.commencement_date
        for commencement in get_repealed_act_commencements()
    }

    assert sso_code_to_date["AA1963"] == date(1963, 12, 13)
    assert sso_code_to_date["RPA1991"] == _COMMENCEMENT_DATE
    assert sso_code_to_date.keys().isdisjoint(
        {"BRA1973", "CEA1973", "ETA1998", "TPCESSCA1972"}
    )

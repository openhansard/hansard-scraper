from datetime import date

import pytest
from sqlalchemy.engine import Engine
from sqlmodel import Session

import scripts.apply_acts_supplement_commencements as script
from crud.acts_supplement_entry import CRUDActsSupplementEntry
from database.acts_supplement import ActsSupplementCapture, ActsSupplementEntry
from exceptions import HansardActsSupplementCommencementError
from schemas.acts_supplement_commencement import ActsSupplementCommencement

_BETTING_COMMENCEMENT = ActsSupplementCommencement(
    act_number="8/1986",
    printed_title="Betting (Amendment) Act 1986",
    commencement_date=date(1986, 2, 25),
    source_url="https://web.archive.org/web/20241001000000/https://sso/8-1986",
)


def _set_commencements(
    monkeypatch: pytest.MonkeyPatch, commencements: list[ActsSupplementCommencement]
) -> None:
    monkeypatch.setattr(
        script, "get_acts_supplement_commencements", lambda: commencements
    )


def _get_act_number_to_date(session: Session) -> dict[str, date | None]:
    session.expire_all()
    return {
        row.act_number: row.commencement_date
        for row in CRUDActsSupplementEntry(session).get_commencement_rows()
    }


@pytest.fixture
def seeded_session(
    scratch_session: Session, scratch_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> Session:
    monkeypatch.setattr(script, "engine", scratch_engine)
    capture = ActsSupplementCapture(
        original_url="https://sso/Browse/Acts-Supp/Published/1986",
        archive_timestamp="20240914000000",
        capture_url="https://web.archive.org/web/20240914000000id_/https://sso/1986",
        content="",
    )
    scratch_session.add(capture)
    scratch_session.flush()
    assert capture.id is not None
    for number, title in (
        (8, "Betting (Amendment) Act 1986"),
        (9, "Common Gaming Houses (Amendment) Act 1986"),
    ):
        scratch_session.add(
            ActsSupplementEntry(
                printed_title=title,
                printed_number=f"Act {number} of 1986",
                link=f"/Acts-Supp/{number}-1986/Published/19860225?DocDate=19860225",
                act_number=f"{number}/1986",
                publication_date=date(1986, 2, 25),
                capture_id=capture.id,
            )
        )
    scratch_session.commit()
    return scratch_session


def test_a_dry_run_writes_nothing_and_a_commit_stores_the_listed_dates(
    seeded_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_commencements(monkeypatch, [_BETTING_COMMENCEMENT])

    script.apply_acts_supplement_commencements(is_commit=False)

    assert set(_get_act_number_to_date(seeded_session).values()) == {None}

    script.apply_acts_supplement_commencements(is_commit=True)

    assert _get_act_number_to_date(seeded_session) == {
        "8/1986": date(1986, 2, 25),
        "9/1986": None,
    }


def test_a_date_dropped_from_the_list_is_cleared(
    seeded_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_commencements(monkeypatch, [_BETTING_COMMENCEMENT])
    script.apply_acts_supplement_commencements(is_commit=True)
    _set_commencements(monkeypatch, [])

    script.apply_acts_supplement_commencements(is_commit=True)

    assert set(_get_act_number_to_date(seeded_session).values()) == {None}


@pytest.mark.parametrize(
    "commencements",
    [
        [_BETTING_COMMENCEMENT, _BETTING_COMMENCEMENT],
        [_BETTING_COMMENCEMENT.model_copy(update={"act_number": "9/1986"})],
        [_BETTING_COMMENCEMENT.model_copy(update={"act_number": "99/1986"})],
    ],
    ids=["listed twice", "another Act's number", "no stored entry"],
)
def test_a_list_the_stored_rows_do_not_support_is_refused(
    seeded_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    commencements: list[ActsSupplementCommencement],
) -> None:
    _set_commencements(monkeypatch, commencements)

    with pytest.raises(HansardActsSupplementCommencementError):
        script.apply_acts_supplement_commencements(is_commit=True)

    assert set(_get_act_number_to_date(seeded_session).values()) == {None}

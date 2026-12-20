import json
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy.engine import Engine
from sqlmodel import Session, select

import scripts.apply_party_affiliations as apply_party_affiliations_script
from database.party_affiliation import PartyAffiliation
from database.speaker import Speaker
from enums import DatePrecision
from exceptions import HansardWriteCheckError
from schemas.party_affiliation import MembershipPartyAffiliations

_LABOUR = "Labour Front"
_WORKERS = "Workers' Party"
_INDEPENDENT = "Independent"
_EXAMPLE_URL = "https://example.org"
_MARSHALL_ID = 1
_ONG_ID = 2


def _get_span(party: str, started_on: str) -> dict[str, object]:
    return {
        "party": party,
        "started_on": started_on,
        "started_on_precision": "DAY",
        "event": "An event.",
        "is_started_on_upper_bound": False,
        "source_url": _EXAMPLE_URL,
    }


def _get_membership(
    name: str, *spans: dict[str, object]
) -> MembershipPartyAffiliations:
    return MembershipPartyAffiliations.model_validate(
        {"name": name, "parliament_number": 0, "affiliations": list(spans)}
    )


def _build_stored(speaker_id: int, party: str, started_on: date) -> PartyAffiliation:
    return PartyAffiliation(
        party=party,
        started_on=started_on,
        started_on_precision=DatePrecision.DAY,
        event="An event.",
        source_url=_EXAMPLE_URL,
        is_started_on_upper_bound=False,
        speaker_id=speaker_id,
    )


def _seed(session: Session) -> None:
    for speaker_id, name in (
        (_MARSHALL_ID, "David Marshall"),
        (_ONG_ID, "Ong Eng Guan"),
    ):
        session.add(
            Speaker(
                id=speaker_id,
                name=name,
                party=_WORKERS,
                is_legislative_assembly=True,
                parliament_number=0,
            )
        )
    session.flush()
    session.add(_build_stored(_MARSHALL_ID, _LABOUR, date(1955, 4, 2)))
    session.add(_build_stored(_MARSHALL_ID, _WORKERS, date(1961, 7, 15)))
    session.add(_build_stored(_ONG_ID, _WORKERS, date(1959, 6, 1)))
    session.commit()


def _get_stored(session: Session) -> set[tuple[int, str, date]]:
    session.expire_all()
    return {
        (row.speaker_id, row.party, row.started_on)
        for row in session.exec(select(PartyAffiliation)).all()
    }


def _set_file(
    monkeypatch: pytest.MonkeyPatch, memberships: list[MembershipPartyAffiliations]
) -> None:
    monkeypatch.setattr(
        apply_party_affiliations_script, "get_party_affiliations", lambda: memberships
    )


@pytest.fixture(autouse=True)
def _use_scratch_database(
    scratch_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(apply_party_affiliations_script, "engine", scratch_engine)


def _marshall_with_independent_replacing_workers() -> MembershipPartyAffiliations:
    return _get_membership(
        "David Marshall",
        _get_span(_LABOUR, "1955-04-02"),
        _get_span(_WORKERS, "1961-07-15"),
        _get_span(_INDEPENDENT, "1963-01-19"),
    )


def test_replaced_span_plans_one_delete_and_one_insert(
    scratch_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed(scratch_session)
    _set_file(
        monkeypatch,
        [
            _get_membership(
                "David Marshall",
                _get_span(_LABOUR, "1955-04-02"),
                _get_span(_WORKERS, "1961-07-16"),
            )
        ],
    )
    plan_path = tmp_path / "plan.json"
    stored_before = _get_stored(scratch_session)

    apply_party_affiliations_script.apply_party_affiliations(plan_path, False)

    plan = json.loads(plan_path.read_text())
    assert [(row["party"], row["started_on"]) for row in plan["to_delete"]] == [
        (_WORKERS, "1961-07-15")
    ]
    assert [(row["party"], row["started_on"]) for row in plan["to_insert"]] == [
        (_WORKERS, "1961-07-16")
    ]
    assert _get_stored(scratch_session) == stored_before


def test_added_span_plans_an_insert_only(
    scratch_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed(scratch_session)
    _set_file(monkeypatch, [_marshall_with_independent_replacing_workers()])
    plan_path = tmp_path / "plan.json"

    apply_party_affiliations_script.apply_party_affiliations(plan_path, False)

    plan = json.loads(plan_path.read_text())
    assert plan["to_delete"] == []
    assert [(row["party"], row["started_on"]) for row in plan["to_insert"]] == [
        (_INDEPENDENT, "1963-01-19")
    ]


def test_commit_leaves_a_membership_the_file_does_not_name_untouched(
    scratch_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed(scratch_session)
    _set_file(monkeypatch, [_marshall_with_independent_replacing_workers()])
    plan_path = tmp_path / "plan.json"
    apply_party_affiliations_script.apply_party_affiliations(plan_path, False)

    apply_party_affiliations_script.apply_party_affiliations(plan_path, True)

    assert _get_stored(scratch_session) == {
        (_MARSHALL_ID, _LABOUR, date(1955, 4, 2)),
        (_MARSHALL_ID, _WORKERS, date(1961, 7, 15)),
        (_MARSHALL_ID, _INDEPENDENT, date(1963, 1, 19)),
        (_ONG_ID, _WORKERS, date(1959, 6, 1)),
    }


def test_commit_refuses_a_plan_that_differs_from_the_reviewed_file(
    scratch_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed(scratch_session)
    _set_file(monkeypatch, [_marshall_with_independent_replacing_workers()])
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps({"to_insert": [], "to_delete": []}))
    stored_before = _get_stored(scratch_session)

    with pytest.raises(HansardWriteCheckError, match="differs from the reviewed plan"):
        apply_party_affiliations_script.apply_party_affiliations(plan_path, True)

    assert _get_stored(scratch_session) == stored_before


def test_second_run_after_a_commit_plans_nothing(
    scratch_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed(scratch_session)
    _set_file(
        monkeypatch,
        [
            _get_membership(
                "David Marshall",
                _get_span(_LABOUR, "1955-04-02"),
                _get_span(_WORKERS, "1961-07-16"),
            ),
        ],
    )
    plan_path = tmp_path / "plan.json"
    apply_party_affiliations_script.apply_party_affiliations(plan_path, False)
    apply_party_affiliations_script.apply_party_affiliations(plan_path, True)

    apply_party_affiliations_script.apply_party_affiliations(plan_path, False)

    assert json.loads(plan_path.read_text()) == {"to_insert": [], "to_delete": []}

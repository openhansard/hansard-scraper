from typing import Optional

import pytest
from sqlmodel import Session, col, select

import database.speech  # noqa: F401 registers Speech so the Report relationship resolves
from database.person import Person
from database.person_redirect import PersonRedirect
from database.speaker import Speaker
from enums import PersonDecisionKind
from exceptions import HansardPersonSplitError
from populate import persons as populate_persons_module
from populate.persons import populate_persons
from schemas.person_decision import PersonDecision, PersonDecisionMember
from services.person import (
    build_person_redirect_plan,
    cluster_speakers,
    validate_can_assign_person_ids,
)


def _build_terence_ho_distinct_decision() -> PersonDecision:
    return PersonDecision(
        person_name=None,
        members=[
            PersonDecisionMember(name="Terence Ho Wee San", parliament_number=9),
            PersonDecisionMember(name="Terence Ho", parliament_number=10),
        ],
        decision=PersonDecisionKind.DISTINCT,
        source="test",
    )


def _get_person_ids(session: Session) -> list[Optional[int]]:
    return [
        person.id
        for person in session.exec(select(Person).order_by(col(Person.id))).all()
    ]


def _get_speaker_person_ids(session: Session) -> list[Optional[int]]:
    return [
        speaker.person_id
        for speaker in session.exec(select(Speaker).order_by(col(Speaker.id))).all()
    ]


def _build_speaker(
    speaker_id: int, name: str, parliament_number: int, person_id: Optional[int] = None
) -> Speaker:
    return Speaker(
        id=speaker_id,
        name=name,
        party="People's Action Party",
        is_legislative_assembly=False,
        parliament_number=parliament_number,
        person_id=person_id,
    )


def test_build_person_redirect_plan_redirects_an_id_a_merge_loses() -> None:
    person_redirect_plan = build_person_redirect_plan(
        {1: 8, 2: 9},
        {2: 8},
        {8: "Lee Kuan Yew", 9: "Lee Kuan Yew (2)"},
        [],
    )

    assert [
        (
            person_redirect.old_person_id,
            person_redirect.old_canonical_name,
            person_redirect.person_id,
        )
        for person_redirect in person_redirect_plan.person_redirects
    ] == [(9, "Lee Kuan Yew (2)", 8)]
    assert person_redirect_plan.old_person_id_to_person_id == {}
    assert person_redirect_plan.lost_person_ids == [9]


def test_build_person_redirect_plan_repoints_a_stored_redirect_to_the_new_target() -> (
    None
):
    person_redirect_plan = build_person_redirect_plan(
        {1: 8, 2: 9},
        {2: 8},
        {8: "Lee Kuan Yew", 9: "Lee Kuan Yew (2)"},
        [PersonRedirect(old_person_id=3, old_canonical_name="Old", person_id=9)],
    )

    assert person_redirect_plan.old_person_id_to_person_id == {3: 8}


def test_build_person_redirect_plan_plans_nothing_when_no_id_is_lost() -> None:
    person_redirect_plan = build_person_redirect_plan(
        {1: 8}, {2: 8}, {8: "Lee Kuan Yew"}, []
    )

    assert person_redirect_plan.person_redirects == []
    assert person_redirect_plan.old_person_id_to_person_id == {}
    assert person_redirect_plan.lost_person_ids == []


def test_build_person_redirect_plan_leaves_a_person_no_speaker_held() -> None:
    person_redirect_plan = build_person_redirect_plan(
        {1: 8}, {}, {7: "Nobody", 8: "Someone"}, []
    )

    assert person_redirect_plan.person_redirects == []
    assert person_redirect_plan.old_person_id_to_person_id == {}
    assert person_redirect_plan.lost_person_ids == []


def test_validate_can_assign_person_ids_refuses_two_clusters_that_claim_one_stored_person() -> (
    None
):
    speakers = [
        _build_speaker(1, "Terence Ho Wee San", 9, person_id=7),
        _build_speaker(2, "Terence Ho", 10, person_id=7),
    ]
    decisions = [_build_terence_ho_distinct_decision()]

    with pytest.raises(HansardPersonSplitError, match="Stored person 7") as error:
        validate_can_assign_person_ids(cluster_speakers(speakers, decisions).clusters)

    assert "'Terence Ho Wee San'" in str(error.value)
    assert "'Terence Ho'" in str(error.value)


def test_validate_can_assign_person_ids_passes_a_merge_of_two_stored_persons() -> None:
    speakers = [
        _build_speaker(1, "Lee Kuan Yew", 1, person_id=8),
        _build_speaker(2, "Lee Kuan Yew", 2, person_id=9),
    ]

    validate_can_assign_person_ids(cluster_speakers(speakers, []).clusters)


def test_populate_persons_deletes_a_merged_person_and_records_its_redirect(
    scratch_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(populate_persons_module, "get_person_decisions", lambda: [])
    monkeypatch.setattr(
        populate_persons_module, "get_person_name_spellings", lambda: []
    )
    scratch_session.add_all(
        [
            Person(id=8, canonical_name="Lee Kuan Yew"),
            Person(id=9, canonical_name="Lee Kuan Yew (P2)"),
        ]
    )
    scratch_session.commit()
    scratch_session.add_all(
        [
            _build_speaker(1, "Lee Kuan Yew", 1, person_id=8),
            _build_speaker(2, "Lee Kuan Yew", 2, person_id=9),
        ]
    )
    scratch_session.commit()

    populate_persons(scratch_session)

    assert _get_person_ids(scratch_session) == [8]
    assert [
        (
            person_redirect.old_person_id,
            person_redirect.old_canonical_name,
            person_redirect.person_id,
        )
        for person_redirect in scratch_session.exec(select(PersonRedirect)).all()
    ] == [(9, "Lee Kuan Yew (P2)", 8)]
    assert _get_speaker_person_ids(scratch_session) == [8, 8]


def test_populate_persons_flattens_a_chain_when_the_target_merges_again(
    scratch_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(populate_persons_module, "get_person_decisions", lambda: [])
    monkeypatch.setattr(
        populate_persons_module, "get_person_name_spellings", lambda: []
    )
    scratch_session.add_all(
        [
            Person(id=8, canonical_name="Lee Kuan Yew"),
            Person(id=9, canonical_name="Lee Kuan Yew (P2)"),
        ]
    )
    scratch_session.commit()
    scratch_session.add(
        PersonRedirect(old_person_id=3, old_canonical_name="Earlier", person_id=9)
    )
    scratch_session.add_all(
        [
            _build_speaker(1, "Lee Kuan Yew", 1, person_id=8),
            _build_speaker(2, "Lee Kuan Yew", 2, person_id=9),
        ]
    )
    scratch_session.commit()

    populate_persons(scratch_session)

    assert {
        person_redirect.old_person_id: person_redirect.person_id
        for person_redirect in scratch_session.exec(select(PersonRedirect)).all()
    } == {3: 8, 9: 8}
    assert _get_person_ids(scratch_session) == [8]


def test_populate_persons_writes_nothing_when_two_clusters_claim_one_stored_person(
    scratch_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        populate_persons_module,
        "get_person_decisions",
        lambda: [_build_terence_ho_distinct_decision()],
    )
    monkeypatch.setattr(
        populate_persons_module, "get_person_name_spellings", lambda: []
    )
    scratch_session.add(Person(id=7, canonical_name="Terence Ho"))
    scratch_session.commit()
    scratch_session.add_all(
        [
            _build_speaker(1, "Terence Ho Wee San", 9, person_id=7),
            _build_speaker(2, "Terence Ho", 10, person_id=7),
        ]
    )
    scratch_session.commit()

    with pytest.raises(HansardPersonSplitError, match="Stored person 7"):
        populate_persons(scratch_session)
    scratch_session.rollback()

    assert _get_person_ids(scratch_session) == [7]
    assert scratch_session.exec(select(PersonRedirect)).all() == []
    assert _get_speaker_person_ids(scratch_session) == [7, 7]

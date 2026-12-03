from typing import Optional

import pytest

from database.person_redirect import PersonRedirect
from database.speaker import Speaker
from enums import PersonDecisionKind
from exceptions import HansardPersonSplitError
from schemas.person_decision import PersonDecision, PersonDecisionMember
from services.person import (
    build_person_redirect_plan,
    cluster_speakers,
    validate_can_assign_person_ids,
)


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


def test_build_person_redirect_plan_repoints_a_stored_redirect_to_the_new_target() -> None:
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


def test_validate_can_assign_person_ids_refuses_two_clusters_that_claim_one_stored_person() -> None:
    speakers = [
        _build_speaker(1, "Terence Ho Wee San", 9, person_id=7),
        _build_speaker(2, "Terence Ho", 10, person_id=7),
    ]
    decisions = [
        PersonDecision(
            person_name=None,
            members=[
                PersonDecisionMember(name="Terence Ho Wee San", parliament_number=9),
                PersonDecisionMember(name="Terence Ho", parliament_number=10),
            ],
            decision=PersonDecisionKind.DISTINCT,
            source="test",
        )
    ]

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

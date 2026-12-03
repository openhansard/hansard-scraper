from database.person_redirect import PersonRedirect
from services.person import build_person_redirect_plan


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

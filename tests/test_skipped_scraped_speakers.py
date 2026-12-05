import pytest
from sqlmodel import Session

import populate.speakers as populate_speakers_module
from database.speaker import Speaker
from enums import LegislativeAssemblyFlag
from populate.speakers import populate_speakers
from schemas.parliament_member_list_response import (
    ParliamentMember,
    ParliamentMemberListResponse,
    ParliamentMembers,
    ParliamentMemberSession,
    ParliamentMembersMeta,
    ParliamentOption,
)
from schemas.skipped_scraped_speaker import SkippedScrapedSpeaker
from schemas.speaker import SpeakerResult
from services.speaker import drop_skipped_speaker_results
from utils.data_files import get_colonial_members, get_skipped_scraped_speakers

_SESSION_ID = "session-1"
_SCRAPED_NAMES = ("Mrs Devan Nair", "Lee Kuan Yew")


def _build_speaker_result(name: str, parliament_number: int) -> SpeakerResult:
    return SpeakerResult(
        name=name,
        party="People's Action Party",
        is_legislative_assembly=False,
        parliament_number=parliament_number,
    )


def _build_parliament_member_list_response() -> ParliamentMemberListResponse:
    return ParliamentMemberListResponse(
        mps=ParliamentMembers(
            meta=ParliamentMembersMeta(filter_count=len(_SCRAPED_NAMES)),
            data=[
                ParliamentMember(
                    full_name=name,
                    party_affliation="People's Action Party",
                    legislative_assembly=LegislativeAssemblyFlag.NO,
                    parliament_session=[
                        ParliamentMemberSession(parliament_sessions_id=_SESSION_ID)
                    ],
                )
                for name in _SCRAPED_NAMES
            ],
        ),
        options=[
            ParliamentOption(title="1st Parliament", parliament_sessions=[_SESSION_ID])
        ],
    )


class _FakeCRUDSpeaker:
    added: list[Speaker] = []

    def __init__(self, session: Session) -> None:
        pass

    def add_many(self, speakers: list[Speaker]) -> None:
        self.added.extend(speakers)


class _FakeSession:
    def commit(self) -> None:
        pass


def test_skip_drops_only_the_listed_name_in_the_listed_parliament() -> None:
    speaker_results = [
        _build_speaker_result("Mrs Devan Nair", 1),
        _build_speaker_result("Mrs Devan Nair", 2),
        _build_speaker_result("Lee Kuan Yew", 1),
    ]

    kept = drop_skipped_speaker_results(
        speaker_results,
        [
            SkippedScrapedSpeaker(
                name="Mrs Devan Nair", parliament_number=1, reason="test"
            )
        ],
    )

    assert [(result.name, result.parliament_number) for result in kept] == [
        ("Mrs Devan Nair", 2),
        ("Lee Kuan Yew", 1),
    ]


def test_data_file_skips_the_member_list_row_that_a_hand_kept_row_covers() -> None:
    skipped_keys = {
        (skipped.name, skipped.parliament_number)
        for skipped in get_skipped_scraped_speakers()
    }
    colonial_keys = {
        (member.name, member.parliament_number) for member in get_colonial_members()
    }

    assert ("Mrs Devan Nair", 1) in skipped_keys
    assert ("Devan Nair, Mrs", 1) in colonial_keys


def test_scrape_commit_stores_no_row_for_a_skipped_member(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _FakeCRUDSpeaker.added = []
    monkeypatch.setattr(
        populate_speakers_module,
        "get_parliament_member_list_response",
        _build_parliament_member_list_response,
    )
    monkeypatch.setattr(populate_speakers_module, "CRUDSpeaker", _FakeCRUDSpeaker)

    populate_speakers(_FakeSession(), is_commit=True)  # pyright: ignore[reportArgumentType]

    assert [speaker.name for speaker in _FakeCRUDSpeaker.added] == ["Lee Kuan Yew"]

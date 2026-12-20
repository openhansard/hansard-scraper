from dataclasses import dataclass
from datetime import date
from itertools import pairwise
from typing import Optional

from database.party_affiliation import PartyAffiliation
from database.report import Report
from database.speaker import Speaker
from enums import DatePrecision
from exceptions import HansardPartyAffiliationError, HansardWriteCheckError
from schemas.party_affiliation import (
    MembershipPartyAffiliations,
    PartyAffiliationSpan,
)


def _get_content(party_affiliation: PartyAffiliation) -> dict[str, object]:
    return party_affiliation.model_dump(exclude={"id"})


def _get_membership_label(name: str, parliament_number: int) -> str:
    return f"{name!r}, Parliament {parliament_number}"


def _get_validated_speaker(
    membership: MembershipPartyAffiliations, speakers: list[Speaker]
) -> Speaker:
    membership_label = _get_membership_label(
        membership.name, membership.parliament_number
    )
    matching_speakers = [
        speaker
        for speaker in speakers
        if speaker.name == membership.name
        and speaker.parliament_number == membership.parliament_number
    ]
    if len(matching_speakers) == 0:
        raise HansardPartyAffiliationError(f"No speaker row for {membership_label}")
    if len(matching_speakers) > 1:
        raise HansardPartyAffiliationError(
            f"{len(matching_speakers)} speaker rows for {membership_label}"
        )
    speaker = matching_speakers[0]
    if speaker.party not in {span.party for span in membership.affiliations}:
        raise HansardPartyAffiliationError(
            f"{membership_label}: the stored party {speaker.party!r} is not among the spans' parties"
        )
    return speaker


def _validate_can_build_spans(membership: MembershipPartyAffiliations) -> None:
    membership_label = _get_membership_label(
        membership.name, membership.parliament_number
    )
    for previous_span, span in pairwise(membership.affiliations):
        if span.started_on <= previous_span.started_on:
            raise HansardPartyAffiliationError(
                f"{membership_label}: span of {span.party!r} starts on {span.started_on}, not after the span before it on {previous_span.started_on}"
            )


def get_source_report_ids(
    memberships: list[MembershipPartyAffiliations],
) -> list[str]:
    return sorted(
        {
            span.source_report_id
            for membership in memberships
            for span in membership.affiliations
            if span.source_report_id is not None
        }
    )


def _validate_source_reports_are_stored(
    memberships: list[MembershipPartyAffiliations], source_reports: list[Report]
) -> None:
    stored_report_ids = {report.report_id for report in source_reports}
    unstored_report_ids = [
        report_id
        for report_id in get_source_report_ids(memberships)
        if report_id not in stored_report_ids
    ]
    if unstored_report_ids:
        raise HansardPartyAffiliationError(
            f"No report row for {len(unstored_report_ids)} source reports: {', '.join(unstored_report_ids)}"
        )


def _get_source_report_row_id(
    span: PartyAffiliationSpan, report_id_to_row_id: dict[str, Optional[int]]
) -> Optional[int]:
    if span.source_report_id is None:
        return None
    return report_id_to_row_id[span.source_report_id]


def build_party_affiliations(
    memberships: list[MembershipPartyAffiliations],
    speakers: list[Speaker],
    source_reports: list[Report],
) -> list[PartyAffiliation]:
    _validate_source_reports_are_stored(memberships, source_reports)
    report_id_to_row_id = {report.report_id: report.id for report in source_reports}
    party_affiliations = []
    for membership in memberships:
        speaker = _get_validated_speaker(membership, speakers)
        _validate_can_build_spans(membership)
        party_affiliations.extend(
            PartyAffiliation(
                party=span.party,
                started_on=span.started_on,
                started_on_precision=span.started_on_precision,
                event=span.event,
                source_url=span.source_url,
                is_started_on_upper_bound=span.is_started_on_upper_bound,
                source_report_id=_get_source_report_row_id(span, report_id_to_row_id),
                speaker_id=speaker.id,
            )
            for span in membership.affiliations
        )
    return party_affiliations


def get_unstored_party_affiliations(
    party_affiliations: list[PartyAffiliation],
    stored_party_affiliations: list[PartyAffiliation],
) -> list[PartyAffiliation]:
    planned_contents = [
        _get_content(party_affiliation) for party_affiliation in party_affiliations
    ]
    stored_contents = [
        _get_content(stored_party_affiliation)
        for stored_party_affiliation in stored_party_affiliations
    ]
    for stored_party_affiliation, stored_content in zip(
        stored_party_affiliations, stored_contents, strict=True
    ):
        if stored_content not in planned_contents:
            raise HansardWriteCheckError(
                f"Speaker {stored_party_affiliation.speaker_id} holds a stored span of {stored_party_affiliation.party!r} "
                f"from {stored_party_affiliation.started_on} that the file does not"
            )
    return [
        party_affiliation
        for party_affiliation, content in zip(
            party_affiliations, planned_contents, strict=True
        )
        if content not in stored_contents
    ]


@dataclass(frozen=True)
class PartyAffiliationChanges:
    to_insert: list[PartyAffiliation]
    to_delete: list[PartyAffiliation]


def get_party_affiliation_changes(
    party_affiliations: list[PartyAffiliation],
    stored_party_affiliations: list[PartyAffiliation],
) -> PartyAffiliationChanges:
    planned_contents = [
        _get_content(party_affiliation) for party_affiliation in party_affiliations
    ]
    stored_contents = [
        _get_content(stored_party_affiliation)
        for stored_party_affiliation in stored_party_affiliations
    ]
    return PartyAffiliationChanges(
        to_insert=[
            party_affiliation
            for party_affiliation, content in zip(
                party_affiliations, planned_contents, strict=True
            )
            if content not in stored_contents
        ],
        to_delete=[
            stored_party_affiliation
            for stored_party_affiliation, content in zip(
                stored_party_affiliations, stored_contents, strict=True
            )
            if content not in planned_contents
        ],
    )


@dataclass(frozen=True)
class PartyOnDate:
    party: str
    is_party_uncertain: bool


def get_party_on_date(
    ballot_party: str, party_affiliations: list[PartyAffiliation], sitting_date: date
) -> PartyOnDate:
    spans = sorted(party_affiliations, key=lambda span: span.started_on)
    started_spans = [span for span in spans if span.started_on <= sitting_date]
    later_spans = [span for span in spans if span.started_on > sitting_date]
    is_month_span_in_month = any(
        span.started_on_precision == DatePrecision.MONTH
        and (span.started_on.year, span.started_on.month)
        == (sitting_date.year, sitting_date.month)
        for span in spans
    )
    if len(spans) == 0:
        return PartyOnDate(ballot_party, is_party_uncertain=False)
    if len(started_spans) == 0:
        return PartyOnDate(ballot_party, is_party_uncertain=True)
    is_party_uncertain = is_month_span_in_month or (
        len(later_spans) > 0 and later_spans[0].is_started_on_upper_bound
    )
    return PartyOnDate(started_spans[-1].party, is_party_uncertain)

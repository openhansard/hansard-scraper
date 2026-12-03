import re
from collections import Counter
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Optional

from database.person_name_spelling import PersonNameSpelling
from database.person_redirect import PersonRedirect
from database.speaker import Speaker
from enums import PersonDecisionKind, PersonNameSpellingKind
from exceptions import HansardDataFileError, HansardPersonSplitError
from schemas.person_decision import PersonDecision, PersonDecisionMember
from schemas.person_name_spelling import PersonNameSpellingEntry
from utils.names import (
    invert_to_natural,
    period_normalize,
    strip_bin,
    strip_title,
)

Key = tuple[str, int]

_TRAILING_DECORATION_RE = re.compile(r"\s+(?:BPM|BBM)$")
_REFUSAL_SAME_PARLIAMENT = "same parliament"
_REFUSAL_DISTINCT_DECISION = "distinct decision"


class _Basis(StrEnum):
    REVIEW_MERGE = "review:merge"
    AUTO_EXACT = "auto:exact"
    AUTO_NORMALISED = "auto:normalised"
    SINGLE = "single"


@dataclass(frozen=True)
class PersonCluster:
    memberships: list[Speaker]
    canonical_name: str
    basis: str


@dataclass(frozen=True)
class ClusterResult:
    clusters: list[PersonCluster] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class PersonRedirectPlan:
    person_redirects: list[PersonRedirect]
    old_person_id_to_person_id: dict[int, int]
    lost_person_ids: list[int]


def normalize_person_name(name: str) -> str:
    natural = invert_to_natural(name) or name
    return period_normalize(strip_bin(strip_title(natural)))


class _SpeakerClusters:
    def __init__(self, speakers: list[Speaker], distinct: set[frozenset[int]]):
        self.parent: dict[int, int] = {speaker.id: speaker.id for speaker in speakers}
        self.members: dict[int, list[Speaker]] = {
            speaker.id: [speaker] for speaker in speakers
        }
        self.distinct: set[frozenset[int]] = distinct
        self.basis: dict[int, _Basis] = {}

    def find(self, speaker_id: int) -> int:
        while self.parent[speaker_id] != speaker_id:
            speaker_id = self.parent[speaker_id]
        return speaker_id

    def get_refusal_reason(self, left_id: int, right_id: int) -> Optional[str]:
        left, right = self.members[left_id], self.members[right_id]
        left_slots = {
            (
                speaker.parliament_number,
                speaker.is_legislative_assembly,
                speaker.is_member,
            )
            for speaker in left
        }
        right_slots = {
            (
                speaker.parliament_number,
                speaker.is_legislative_assembly,
                speaker.is_member,
            )
            for speaker in right
        }
        if left_slots & right_slots:
            return _REFUSAL_SAME_PARLIAMENT
        if any(
            frozenset((left_speaker.id, right_speaker.id)) in self.distinct
            for left_speaker in left
            for right_speaker in right
        ):
            return _REFUSAL_DISTINCT_DECISION
        return None

    def union(self, left_id: int, right_id: int, basis: _Basis) -> Optional[str]:
        left_id, right_id = self.find(left_id), self.find(right_id)
        if left_id == right_id:
            return None
        if (refusal_reason := self.get_refusal_reason(left_id, right_id)) is not None:
            return refusal_reason
        self.parent[right_id] = left_id
        self.members[left_id] += self.members.pop(right_id)
        self.basis[left_id] = basis
        return None


def _get_canonical_name(cluster: list[Speaker]) -> str:
    name_to_count = Counter(speaker.name for speaker in cluster)
    most_common_name = max(
        cluster,
        key=lambda speaker: (
            name_to_count[speaker.name],
            speaker.parliament_number,
            len(speaker.name),
        ),
    ).name
    return _TRAILING_DECORATION_RE.sub(
        "", invert_to_natural(most_common_name) or most_common_name
    )


def _get_member_keys(members: list[PersonDecisionMember]) -> list[Key]:
    return [(member.name, member.parliament_number) for member in members]


def cluster_speakers(
    speakers: list[Speaker], decisions: list[PersonDecision]
) -> ClusterResult:
    key_to_speaker = {
        (speaker.name, speaker.parliament_number): speaker for speaker in speakers
    }
    for decision in decisions:
        for key in _get_member_keys(decision.members):
            try:
                key_to_speaker[key]
            except KeyError as error:
                raise HansardDataFileError(
                    f"data/person_decisions.json names no speaker row: {key}"
                ) from error
    distinct = {
        frozenset((key_to_speaker[left_key].id, key_to_speaker[right_key].id))
        for decision in decisions
        if decision.decision == PersonDecisionKind.DISTINCT
        for left_key in _get_member_keys(decision.members)
        for right_key in _get_member_keys(decision.members)
        if left_key != right_key
    }
    clusters = _SpeakerClusters(speakers, distinct)
    cluster_result = ClusterResult()
    speaker_id_to_person_name: dict[int, str] = {}

    for decision in decisions:
        if decision.decision != PersonDecisionKind.MERGE:
            continue
        member_keys = _get_member_keys(decision.members)
        first, *rest = (key_to_speaker[key].id for key in member_keys)
        for other in rest:
            if (
                refusal_reason := clusters.union(first, other, _Basis.REVIEW_MERGE)
            ) is not None:
                raise HansardDataFileError(
                    f"data/person_decisions.json merge decision refused ({refusal_reason}): {member_keys}"
                )
        if decision.person_name:
            speaker_id_to_person_name[first] = decision.person_name

    for decision in decisions:
        if decision.decision != PersonDecisionKind.NAME:
            continue
        speaker_id_to_person_name[
            key_to_speaker[_get_member_keys(decision.members)[0]].id
        ] = decision.person_name

    for basis, key_function in (
        (_Basis.AUTO_EXACT, lambda speaker: speaker.name),
        (
            _Basis.AUTO_NORMALISED,
            lambda speaker: normalize_person_name(speaker.name),
        ),
    ):
        key_to_speaker_ids: dict[str, list[int]] = {}
        for speaker in speakers:
            key_to_speaker_ids.setdefault(key_function(speaker), []).append(speaker.id)
        for key, speaker_ids in key_to_speaker_ids.items():
            for other in speaker_ids[1:]:
                if (
                    refusal_reason := clusters.union(speaker_ids[0], other, basis)
                ) is not None:
                    cluster_result.conflicts.append(
                        f"{basis} {key!r}: {refusal_reason}"
                    )

    for root, members in clusters.members.items():
        members = sorted(members, key=lambda speaker: speaker.parliament_number)
        decided = [
            speaker_id_to_person_name[speaker.id]
            for speaker in members
            if speaker.id in speaker_id_to_person_name
        ]
        cluster_result.clusters.append(
            PersonCluster(
                memberships=members,
                canonical_name=decided[0] if decided else _get_canonical_name(members),
                basis=clusters.basis.get(root, _Basis.SINGLE).value,
            )
        )
    return cluster_result


def validate_can_assign_person_ids(person_clusters: list[PersonCluster]) -> None:
    stored_person_id_to_canonical_name: dict[int, str] = {}
    for person_cluster in person_clusters:
        for stored_person_id in sorted(
            {
                speaker.person_id
                for speaker in person_cluster.memberships
                if speaker.person_id is not None
            }
        ):
            claimed_canonical_name = stored_person_id_to_canonical_name.get(
                stored_person_id
            )
            if claimed_canonical_name is not None:
                raise HansardPersonSplitError(
                    f"Stored person {stored_person_id} is claimed by clusters {claimed_canonical_name!r} and {person_cluster.canonical_name!r}"
                )
            stored_person_id_to_canonical_name[stored_person_id] = (
                person_cluster.canonical_name
            )


def build_person_name_spellings(
    entries: list[PersonNameSpellingEntry],
    key_to_person_id: dict[Key, int],
    person_id_to_canonical_name: dict[int, str],
) -> list[PersonNameSpelling]:
    person_id_to_ordinal: Counter[int] = Counter()
    person_name_spellings: list[PersonNameSpelling] = []
    for entry in entries:
        key = (entry.member.name, entry.member.parliament_number)
        try:
            person_id = key_to_person_id[key]
        except KeyError as error:
            raise HansardDataFileError(
                f"data/person_name_spellings.json names no speaker row: {key}"
            ) from error
        canonical_name = person_id_to_canonical_name[person_id]
        if (entry.spelling == canonical_name) != (
            entry.kind == PersonNameSpellingKind.CANONICAL
        ):
            raise HansardDataFileError(
                f"data/person_name_spellings.json marks {entry.spelling!r} {entry.kind} for person {person_id}, named {canonical_name!r}"
            )
        person_id_to_ordinal[person_id] += 1
        person_name_spellings.append(
            PersonNameSpelling(
                ordinal=person_id_to_ordinal[person_id],
                spelling=entry.spelling,
                kind=entry.kind,
                note=entry.note,
                person_id=person_id,
            )
        )
    return person_name_spellings


def build_person_redirect_plan(
    speaker_id_to_stored_person_id: dict[int, int],
    speaker_id_to_updated_person_id: dict[int, int],
    person_id_to_stored_canonical_name: dict[int, str],
    stored_person_redirects: list[PersonRedirect],
) -> PersonRedirectPlan:
    speaker_id_to_person_id = (
        speaker_id_to_stored_person_id | speaker_id_to_updated_person_id
    )
    kept_person_ids = set(speaker_id_to_person_id.values())
    lost_person_id_to_person_id = {
        stored_person_id: speaker_id_to_person_id[speaker_id]
        for speaker_id, stored_person_id in speaker_id_to_stored_person_id.items()
        if stored_person_id not in kept_person_ids
    }
    return PersonRedirectPlan(
        person_redirects=[
            PersonRedirect(
                old_person_id=lost_person_id,
                old_canonical_name=person_id_to_stored_canonical_name[lost_person_id],
                person_id=person_id,
            )
            for lost_person_id, person_id in sorted(lost_person_id_to_person_id.items())
        ],
        old_person_id_to_person_id={
            stored_person_redirect.old_person_id: lost_person_id_to_person_id[
                stored_person_redirect.person_id
            ]
            for stored_person_redirect in stored_person_redirects
            if stored_person_redirect.person_id in lost_person_id_to_person_id
        },
        lost_person_ids=sorted(lost_person_id_to_person_id),
    )

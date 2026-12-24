from sqlmodel import Session, col, delete, select

from database.party_affiliation import PartyAffiliation


class CRUDPartyAffiliation:
    def __init__(self, session: Session):
        self.session = session

    def add_many(self, party_affiliations: list[PartyAffiliation]) -> None:
        self.session.add_all(party_affiliations)
        self.session.flush()

    def get_by_speaker_ids(self, speaker_ids: list[int]) -> list[PartyAffiliation]:
        statement = select(PartyAffiliation).where(
            col(PartyAffiliation.speaker_id).in_(speaker_ids)
        )
        return list(self.session.exec(statement).all())

    def get_by_source_report_ids(
        self, source_report_ids: list[int]
    ) -> list[PartyAffiliation]:
        statement = select(PartyAffiliation).where(
            col(PartyAffiliation.source_report_id).in_(source_report_ids)
        )
        return list(self.session.exec(statement).all())

    def delete_by_ids(self, party_affiliation_ids: list[int]) -> int:
        if not party_affiliation_ids:
            return 0

        statement = delete(PartyAffiliation).where(
            col(PartyAffiliation.id).in_(party_affiliation_ids)
        )
        return self.session.exec(statement).rowcount

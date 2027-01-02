from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from exceptions import HansardDataFileError
from schemas.acts_supplement_commencement import (
    ActsSupplementCommencement,
    ActsSupplementCommencements,
)
from schemas.attendance_cleanup import AttendanceCleanup
from schemas.bill_review_ruling import BillReviewRuling, BillReviewRulings
from schemas.bill_title_correction import BillTitleCorrection, BillTitleCorrections
from schemas.constituency_names import ConstituencyNames
from schemas.excluded_report_id import ExcludedReportId, ExcludedReportIds
from schemas.hand_check_office_holder import (
    HandCheckOfficeHolder,
    HandCheckOfficeHolders,
)
from schemas.hand_kept_act_link import HandKeptActLink, HandKeptActLinks
from schemas.hand_kept_bill import HandKeptBill, HandKeptBills
from schemas.hand_kept_budget_debate import HandKeptBudgetDebate, HandKeptBudgetDebates
from schemas.hand_kept_budget_kind import HandKeptBudgetKind, HandKeptBudgetKinds
from schemas.hand_kept_lapsed_bill import HandKeptLapsedBill, HandKeptLapsedBills
from schemas.hand_kept_member import HandKeptMember, HandKeptMembers
from schemas.hand_kept_passed_bill import HandKeptPassedBill, HandKeptPassedBills
from schemas.hand_kept_put_forward import HandKeptPutForward, HandKeptPutForwards
from schemas.hand_kept_question_repeat import (
    HandKeptQuestionRepeat,
    HandKeptQuestionRepeats,
)
from schemas.hand_kept_repealed_act_name import (
    HandKeptRepealedActName,
    HandKeptRepealedActNames,
)
from schemas.hand_kept_report_pair import HandKeptReportPair, HandKeptReportPairs
from schemas.hand_kept_select_committee_report import (
    HandKeptSelectCommitteeReport,
    HandKeptSelectCommitteeReports,
)
from schemas.hand_read_amendment import HandReadAmendment, HandReadAmendments
from schemas.hand_read_motion_result import (
    HandReadMotionResult,
    HandReadMotionResults,
)
from schemas.head_of_state import HeadOfState, HeadsOfState
from schemas.leave_date_misprint import LeaveDateMisprint, LeaveDateMisprints
from schemas.leave_heading_year import LeaveHeadingYear, LeaveHeadingYears
from schemas.leave_line_reading import LeaveLineReading, LeaveLineReadings
from schemas.leave_name_misprint import LeaveNameMisprint, LeaveNameMisprints
from schemas.listed_turn import ListedTurn, ListedTurns
from schemas.ministry_list import (
    MinistryNames,
    MinistrySeeAlsoEntries,
    MinistrySeeAlsoEntry,
    OfficeTitleMinistryEntries,
    OfficeTitleMinistryEntry,
)
from schemas.minutes_file_address import MinutesFileAddress, MinutesFileAddresses
from schemas.office_check_minister import OfficeCheckMinister, OfficeCheckMinisters
from schemas.party_affiliation import (
    MembershipPartyAffiliations,
    PartyAffiliationMemberships,
)
from schemas.person_decision import PersonDecision, PersonDecisions
from schemas.person_name_spelling import (
    PersonNameSpellingEntries,
    PersonNameSpellingEntry,
)
from schemas.recheck_first_sitting import RecheckFirstSitting, RecheckFirstSittings
from schemas.repealed_act_commencement import (
    RepealedActCommencement,
    RepealedActCommencements,
)
from schemas.report_link_title_correction import (
    ReportLinkTitleCorrection,
    ReportLinkTitleCorrections,
)
from schemas.report_title_correction import (
    ReportTitleCorrection,
    ReportTitleCorrections,
)
from schemas.restored_act import RestoredAct, RestoredActs
from schemas.resumption_heading_misprint import (
    ResumptionHeadingMisprint,
    ResumptionHeadingMisprints,
)
from schemas.skipped_scraped_speaker import (
    SkippedScrapedSpeaker,
    SkippedScrapedSpeakers,
)
from schemas.speaker_override import SpeakerOverrides
from schemas.unlabelled_speech import (
    UnlabelledSpeechRange,
    UnlabelledSpeechRanges,
)

_DATA_DIRECTORY = Path(__file__).parent.parent / "data"
EXCLUDED_REPORT_IDS_FILE = _DATA_DIRECTORY / "excluded_report_ids.json"
_BILL_REVIEW_RULINGS_FILE = _DATA_DIRECTORY / "bill_review_rulings.json"
_BILL_TITLE_CORRECTIONS_FILE = _DATA_DIRECTORY / "bill_title_corrections.json"
_CONSTITUENCY_NAMES_FILE = _DATA_DIRECTORY / "constituency_names.json"
_COLONIAL_MEMBERS_FILE = _DATA_DIRECTORY / "colonial_la_members.json"
_UNSCRAPED_MEMBERS_FILE = _DATA_DIRECTORY / "unscraped_members.json"
_SPEAKER_OVERRIDES_FILE = _DATA_DIRECTORY / "speaker_overrides.json"
_SKIPPED_SCRAPED_SPEAKERS_FILE = _DATA_DIRECTORY / "skipped_scraped_speakers.json"
_HAND_KEPT_ACT_LINKS_FILE = _DATA_DIRECTORY / "hand_kept_act_links.json"
_HAND_KEPT_BILLS_FILE = _DATA_DIRECTORY / "hand_kept_bills.json"
_HAND_KEPT_BUDGET_DEBATES_FILE = _DATA_DIRECTORY / "hand_kept_budget_debates.json"
_HAND_KEPT_BUDGET_KINDS_FILE = _DATA_DIRECTORY / "hand_kept_budget_kinds.json"
_HAND_KEPT_LAPSED_BILLS_FILE = _DATA_DIRECTORY / "hand_kept_lapsed_bills.json"
_HAND_KEPT_PASSED_BILLS_FILE = _DATA_DIRECTORY / "hand_kept_passed_bills.json"
_HAND_KEPT_PUT_FORWARD_FILE = _DATA_DIRECTORY / "hand_kept_put_forward.json"
_HAND_KEPT_REPEALED_ACT_NAMES_FILE = (
    _DATA_DIRECTORY / "hand_kept_repealed_act_names.json"
)
_HAND_KEPT_REPORT_PAIRS_FILE = _DATA_DIRECTORY / "hand_kept_report_pairs.json"
_HAND_KEPT_SELECT_COMMITTEE_REPORTS_FILE = (
    _DATA_DIRECTORY / "hand_kept_select_committee_reports.json"
)
_HAND_KEPT_QUESTION_REPEATS_FILE = _DATA_DIRECTORY / "question_repeats.json"
_HAND_READ_AMENDMENTS_FILE = _DATA_DIRECTORY / "hand_read_amendments.json"
_HAND_READ_MOTION_RESULTS_FILE = _DATA_DIRECTORY / "hand_read_motion_results.json"
_HEADS_OF_STATE_FILE = _DATA_DIRECTORY / "heads_of_state.json"
_UNLABELLED_SPEECH_FILE = _DATA_DIRECTORY / "unlabelled_speech.json"
_LISTED_TURNS_FILE = _DATA_DIRECTORY / "listed_turns.json"
_PARTY_AFFILIATIONS_FILE = _DATA_DIRECTORY / "party_affiliations.json"
_ATTENDANCE_CLEANUP_FILE = _DATA_DIRECTORY / "attendance_cleanup.json"
_PERSON_DECISIONS_FILE = _DATA_DIRECTORY / "person_decisions.json"
_PERSON_NAME_SPELLINGS_FILE = _DATA_DIRECTORY / "person_name_spellings.json"
_HAND_CHECK_OFFICE_HOLDERS_FILE = _DATA_DIRECTORY / "hand_check_office_holders.json"
_MINISTRY_NAMES_FILE = _DATA_DIRECTORY / "ministry_names.json"
_MINUTES_FILE_ADDRESSES_FILE = _DATA_DIRECTORY / "minutes_file_addresses.json"
_OFFICE_TITLE_MINISTRIES_FILE = _DATA_DIRECTORY / "office_title_ministries.json"
_MINISTRY_SEE_ALSO_FILE = _DATA_DIRECTORY / "ministry_see_also.json"
_OFFICE_CHECK_MINISTERS_FILE = _DATA_DIRECTORY / "office_check_ministers.json"
_REPORT_LINK_TITLE_CORRECTIONS_FILE = (
    _DATA_DIRECTORY / "report_link_title_corrections.json"
)
_REPORT_TITLE_CORRECTIONS_FILE = _DATA_DIRECTORY / "report_title_corrections.json"
_RESUMPTION_HEADING_MISPRINTS_FILE = (
    _DATA_DIRECTORY / "resumption_heading_misprints.json"
)
_LEAVE_HEADING_YEARS_FILE = _DATA_DIRECTORY / "leave_heading_years.json"
_LEAVE_LINE_READINGS_FILE = _DATA_DIRECTORY / "leave_line_readings.json"
_LEAVE_DATE_MISPRINTS_FILE = _DATA_DIRECTORY / "leave_date_misprints.json"
_LEAVE_NAME_MISPRINTS_FILE = _DATA_DIRECTORY / "leave_name_misprints.json"
_RECHECK_FIRST_SITTINGS_FILE = _DATA_DIRECTORY / "recheck_first_sittings.json"
_REPEALED_ACT_COMMENCEMENTS_FILE = _DATA_DIRECTORY / "repealed_act_commencements.json"
_RESTORED_ACTS_FILE = _DATA_DIRECTORY / "restored_acts.json"
_ACTS_SUPPLEMENT_COMMENCEMENTS_FILE = (
    _DATA_DIRECTORY / "acts_supplement_commencements.json"
)

_SchemaT = TypeVar("_SchemaT", bound=BaseModel)


def _read_data_file(path: Path, schema: type[_SchemaT]) -> _SchemaT:
    try:
        return schema.model_validate_json(path.read_bytes())
    except ValidationError as error:
        raise HansardDataFileError(
            f"{path.name} does not match its schema: {error}"
        ) from error


def get_excluded_report_ids() -> list[ExcludedReportId]:
    return _read_data_file(EXCLUDED_REPORT_IDS_FILE, ExcludedReportIds).root


def get_constituency_names() -> ConstituencyNames:
    return _read_data_file(_CONSTITUENCY_NAMES_FILE, ConstituencyNames)


def get_colonial_members() -> list[HandKeptMember]:
    return _read_data_file(_COLONIAL_MEMBERS_FILE, HandKeptMembers).root


def get_unscraped_members() -> list[HandKeptMember]:
    return _read_data_file(_UNSCRAPED_MEMBERS_FILE, HandKeptMembers).root


def get_speaker_overrides() -> SpeakerOverrides:
    return _read_data_file(_SPEAKER_OVERRIDES_FILE, SpeakerOverrides)


def get_skipped_scraped_speakers() -> list[SkippedScrapedSpeaker]:
    return _read_data_file(_SKIPPED_SCRAPED_SPEAKERS_FILE, SkippedScrapedSpeakers).root


def get_heads_of_state() -> list[HeadOfState]:
    return _read_data_file(_HEADS_OF_STATE_FILE, HeadsOfState).root


def get_unlabelled_speech_ranges() -> list[UnlabelledSpeechRange]:
    return _read_data_file(_UNLABELLED_SPEECH_FILE, UnlabelledSpeechRanges).root


def get_listed_turns() -> list[ListedTurn]:
    return _read_data_file(_LISTED_TURNS_FILE, ListedTurns).root


def get_report_id_to_listed_turns() -> dict[str, list[ListedTurn]]:
    report_id_to_listed_turns: dict[str, list[ListedTurn]] = {}
    for listed_turn in get_listed_turns():
        report_id_to_listed_turns.setdefault(listed_turn.report_id, []).append(
            listed_turn
        )
    return report_id_to_listed_turns


def get_party_affiliations() -> list[MembershipPartyAffiliations]:
    return _read_data_file(_PARTY_AFFILIATIONS_FILE, PartyAffiliationMemberships).root


def get_attendance_cleanup() -> AttendanceCleanup:
    return _read_data_file(_ATTENDANCE_CLEANUP_FILE, AttendanceCleanup)


def get_person_decisions() -> list[PersonDecision]:
    return _read_data_file(_PERSON_DECISIONS_FILE, PersonDecisions).root


def get_person_name_spellings() -> list[PersonNameSpellingEntry]:
    return _read_data_file(_PERSON_NAME_SPELLINGS_FILE, PersonNameSpellingEntries).root


def get_hand_check_office_holders() -> list[HandCheckOfficeHolder]:
    return _read_data_file(_HAND_CHECK_OFFICE_HOLDERS_FILE, HandCheckOfficeHolders).root


def get_bill_title_corrections() -> list[BillTitleCorrection]:
    return _read_data_file(_BILL_TITLE_CORRECTIONS_FILE, BillTitleCorrections).root


def get_hand_kept_bills() -> list[HandKeptBill]:
    return _read_data_file(_HAND_KEPT_BILLS_FILE, HandKeptBills).root


def get_hand_kept_budget_debates() -> list[HandKeptBudgetDebate]:
    return _read_data_file(_HAND_KEPT_BUDGET_DEBATES_FILE, HandKeptBudgetDebates).root


def get_hand_kept_budget_kinds() -> list[HandKeptBudgetKind]:
    return _read_data_file(_HAND_KEPT_BUDGET_KINDS_FILE, HandKeptBudgetKinds).root


def get_hand_kept_lapsed_bills() -> list[HandKeptLapsedBill]:
    return _read_data_file(_HAND_KEPT_LAPSED_BILLS_FILE, HandKeptLapsedBills).root


def get_hand_kept_repealed_act_names() -> list[HandKeptRepealedActName]:
    return _read_data_file(
        _HAND_KEPT_REPEALED_ACT_NAMES_FILE, HandKeptRepealedActNames
    ).root


def get_hand_kept_report_pairs() -> list[HandKeptReportPair]:
    return _read_data_file(_HAND_KEPT_REPORT_PAIRS_FILE, HandKeptReportPairs).root


def get_hand_kept_passed_bills() -> list[HandKeptPassedBill]:
    return _read_data_file(_HAND_KEPT_PASSED_BILLS_FILE, HandKeptPassedBills).root


def get_bill_review_rulings() -> list[BillReviewRuling]:
    return _read_data_file(_BILL_REVIEW_RULINGS_FILE, BillReviewRulings).root


def get_hand_kept_select_committee_reports() -> list[HandKeptSelectCommitteeReport]:
    return _read_data_file(
        _HAND_KEPT_SELECT_COMMITTEE_REPORTS_FILE, HandKeptSelectCommitteeReports
    ).root


def get_acts_supplement_commencements() -> list[ActsSupplementCommencement]:
    return _read_data_file(
        _ACTS_SUPPLEMENT_COMMENCEMENTS_FILE, ActsSupplementCommencements
    ).root


def get_repealed_act_commencements() -> list[RepealedActCommencement]:
    return _read_data_file(
        _REPEALED_ACT_COMMENCEMENTS_FILE, RepealedActCommencements
    ).root


def get_restored_acts() -> list[RestoredAct]:
    return _read_data_file(_RESTORED_ACTS_FILE, RestoredActs).root


def get_hand_kept_act_links() -> list[HandKeptActLink]:
    return _read_data_file(_HAND_KEPT_ACT_LINKS_FILE, HandKeptActLinks).root


def get_hand_kept_question_repeats() -> list[HandKeptQuestionRepeat]:
    return _read_data_file(
        _HAND_KEPT_QUESTION_REPEATS_FILE, HandKeptQuestionRepeats
    ).root


def get_ministry_names() -> list[str]:
    return _read_data_file(_MINISTRY_NAMES_FILE, MinistryNames).root


def get_office_title_ministries() -> list[OfficeTitleMinistryEntry]:
    return _read_data_file(
        _OFFICE_TITLE_MINISTRIES_FILE, OfficeTitleMinistryEntries
    ).root


def get_ministry_see_also() -> list[MinistrySeeAlsoEntry]:
    return _read_data_file(_MINISTRY_SEE_ALSO_FILE, MinistrySeeAlsoEntries).root


def get_office_check_ministers() -> list[OfficeCheckMinister]:
    return _read_data_file(_OFFICE_CHECK_MINISTERS_FILE, OfficeCheckMinisters).root


def get_report_link_title_corrections() -> list[ReportLinkTitleCorrection]:
    return _read_data_file(
        _REPORT_LINK_TITLE_CORRECTIONS_FILE, ReportLinkTitleCorrections
    ).root


def get_report_title_corrections() -> list[ReportTitleCorrection]:
    return _read_data_file(_REPORT_TITLE_CORRECTIONS_FILE, ReportTitleCorrections).root


def get_resumption_heading_misprints() -> list[ResumptionHeadingMisprint]:
    return _read_data_file(
        _RESUMPTION_HEADING_MISPRINTS_FILE, ResumptionHeadingMisprints
    ).root


def get_leave_date_misprints() -> list[LeaveDateMisprint]:
    return _read_data_file(_LEAVE_DATE_MISPRINTS_FILE, LeaveDateMisprints).root


def get_leave_name_misprints() -> list[LeaveNameMisprint]:
    return _read_data_file(_LEAVE_NAME_MISPRINTS_FILE, LeaveNameMisprints).root


def get_leave_heading_years() -> list[LeaveHeadingYear]:
    return _read_data_file(_LEAVE_HEADING_YEARS_FILE, LeaveHeadingYears).root


def get_recheck_first_sittings() -> list[RecheckFirstSitting]:
    return _read_data_file(_RECHECK_FIRST_SITTINGS_FILE, RecheckFirstSittings).root


def get_leave_line_readings() -> list[LeaveLineReading]:
    return _read_data_file(_LEAVE_LINE_READINGS_FILE, LeaveLineReadings).root


def get_minutes_file_addresses() -> list[MinutesFileAddress]:
    return _read_data_file(_MINUTES_FILE_ADDRESSES_FILE, MinutesFileAddresses).root


def get_hand_kept_put_forwards() -> list[HandKeptPutForward]:
    return _read_data_file(_HAND_KEPT_PUT_FORWARD_FILE, HandKeptPutForwards).root


def get_hand_read_amendments() -> list[HandReadAmendment]:
    return _read_data_file(_HAND_READ_AMENDMENTS_FILE, HandReadAmendments).root


def get_hand_read_motion_results() -> list[HandReadMotionResult]:
    return _read_data_file(_HAND_READ_MOTION_RESULTS_FILE, HandReadMotionResults).root

class HansardError(Exception):
    pass


class HansardGatewayError(HansardError):
    pass


# NOTE: not a HansardGatewayError, so the callers that skip or retry a gateway failure let a 403 end the run
class HansardForbiddenError(HansardError):
    pass


class HansardSearchRangeError(HansardError):
    pass


class HansardMemberListError(HansardError):
    pass


class HansardDataFileError(HansardError):
    pass


class HansardSittingReportError(HansardError):
    pass


class HansardUnlabelledSpeechError(HansardError):
    pass


class HansardListedTurnError(HansardError):
    pass


class HansardWriteTargetError(HansardError):
    pass


class HansardWriteCheckError(HansardError):
    pass


class HansardPartyAffiliationError(HansardError):
    pass


class HansardRefreshHaltError(HansardError):
    pass


class HansardRefreshFailureError(HansardError):
    pass


class HansardRefreshRunError(HansardError):
    pass


class HansardRecheckHaltError(HansardError):
    pass


class HansardRecheckRunError(HansardError):
    pass


class HansardTestGuardError(HansardError):
    pass


class HansardHandCheckError(HansardError):
    pass


class HansardOfficeCheckError(HansardError):
    pass


class HansardActHistoryError(HansardError):
    pass


class HansardHandKeptEntryError(HansardError):
    pass


class HansardRepealedActCommencementError(HansardError):
    pass


class HansardActsSupplementCommencementError(HansardError):
    pass


class HansardSsoListingError(HansardError):
    pass


class HansardActsSupplementError(HansardError):
    pass


class HansardBillsSupplementError(HansardError):
    pass


class HansardEgazetteSupplementError(HansardError):
    pass


class HansardRepealedActsListingError(HansardError):
    pass


class HansardReportLinkCheckError(HansardError):
    pass


class HansardBillKeyError(HansardError):
    pass


class HansardLawLinkCheckError(HansardError):
    pass


class HansardAttachedFileError(HansardError):
    pass


class HansardReportPictureError(HansardError):
    pass


class HansardMinutesIndexError(HansardError):
    pass


class HansardMinutesIndexUnavailableError(HansardMinutesIndexError):
    pass


class HansardSelectCommitteeListUnavailableError(HansardError):
    pass


class HansardMinutesFileError(HansardError):
    pass


class HansardDivisionCheckError(HansardError):
    pass


class HansardLeaveSectionCheckError(HansardError):
    pass


class HansardLeaveReadingCheckError(HansardError):
    pass


class HansardOfficeHolderCheckError(HansardError):
    pass


class HansardSettingError(HansardError):
    pass


class HansardPersonSplitError(HansardError):
    pass

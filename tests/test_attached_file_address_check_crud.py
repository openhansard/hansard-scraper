from datetime import datetime, timedelta, timezone

from sqlmodel import Session

from crud.attached_file_address_check import CRUDAttachedFileAddressCheck
from database.attached_file_address_check import AttachedFileAddressCheck
from enums import AttachedFileAddressFinding

_SINGAPORE = timezone(timedelta(hours=8))
_EARLIER_CHECK_AT = datetime(2026, 11, 13, 6, 25, 44, tzinfo=_SINGAPORE)
_LATER_CHECK_AT = datetime(2026, 11, 29, 19, 50, 19, tzinfo=_SINGAPORE)
_TWICE_CHECKED_VALUE = "20250303/vernacular-Part 1.pdf"
_ONCE_CHECKED_VALUE = "20210202/annex-Annex 1.pdf"
_UNCHECKED_VALUE = "20210202/annex-Annex 2.pdf"
_OK_STATUS = 200
_FORBIDDEN_STATUS = 403


def _build_address_check(
    download_value: str,
    checked_at: datetime,
    status_code: int,
    finding: AttachedFileAddressFinding,
) -> AttachedFileAddressCheck:
    return AttachedFileAddressCheck(
        download_value=download_value,
        status_code=status_code,
        content_type="application/pdf",
        content_disposition=None,
        checked_at=checked_at,
        is_body_empty=False,
        finding=finding,
    )


def test_latest_read_returns_the_later_check_of_an_address_checked_twice(
    scratch_session: Session,
) -> None:
    CRUDAttachedFileAddressCheck(scratch_session).add_many(
        [
            _build_address_check(
                _TWICE_CHECKED_VALUE,
                _EARLIER_CHECK_AT,
                _OK_STATUS,
                AttachedFileAddressFinding.ANSWERED,
            ),
            _build_address_check(
                _TWICE_CHECKED_VALUE,
                _LATER_CHECK_AT,
                _FORBIDDEN_STATUS,
                AttachedFileAddressFinding.FAILED,
            ),
            _build_address_check(
                _ONCE_CHECKED_VALUE,
                _EARLIER_CHECK_AT,
                _OK_STATUS,
                AttachedFileAddressFinding.ANSWERED,
            ),
        ]
    )
    scratch_session.commit()

    latest_checks = CRUDAttachedFileAddressCheck(
        scratch_session
    ).get_latest_by_download_values(
        [_TWICE_CHECKED_VALUE, _ONCE_CHECKED_VALUE, _UNCHECKED_VALUE]
    )

    assert [
        (
            latest_check.download_value,
            latest_check.checked_at,
            latest_check.finding,
        )
        for latest_check in latest_checks
    ] == [
        (_ONCE_CHECKED_VALUE, _EARLIER_CHECK_AT, AttachedFileAddressFinding.ANSWERED),
        (_TWICE_CHECKED_VALUE, _LATER_CHECK_AT, AttachedFileAddressFinding.FAILED),
    ]

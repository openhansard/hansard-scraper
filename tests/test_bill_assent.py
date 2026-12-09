from datetime import date
from typing import Optional

import pytest

from enums import BillAssentDateKind, BillAssentRefusalReason
from schemas.sitting_a2b_item import SittingA2bItem
from services.bill_assent import (
    AssentBill,
    LongTitleBill,
    NoticeAssent,
    PrintedAssent,
    get_a2b_assent_title_key,
    get_bill_assent_matching,
    get_first_reading_long_title_key,
    get_long_title_assent_matching,
    get_long_title_key,
    get_printed_assent_title_key,
    get_undated_assent_refusal,
    parse_a2b_assents,
    parse_printed_assents,
    parse_printed_long_title_assents,
    parse_undated_printed_assents,
)

_PENSIONS_1962_NOTICE = """\
Section Name:| ASSENTS TO BILLS PASSED
Title:| MESSAGE FROM THE YANG DI-PERTUAN NEGARA (Assents to Bills passed)
**MESSAGE FROM THE YANG DI-PERTUAN NEGARA (Assents to Bills passed)**

Honourable Members are informed that His Excellency the Yang di-pertuan Negara has, on the days stated, assented to the following Bills:-

13th July, 1962

(i) The Final Appropriation (1961) Bill.

(ii) The Pensions (Amendment) Bill.

(iii) The Advocates and Solicitors (Amendment) Bill.

14th July, 1962

(i) The Tariff Advisory Commission Bill.
"""
_RESERVED_1958_NOTICE = """\
Section Name:| ASSENTS TO BILLS PASSED
**Mr Speaker:** I have received two messages from His Excellency the Governor. The first message dated the 18th June, 1958, informs me that, in accordance with the provisions of section 62 (2) of the Singapore Colony Orders in Council, 1955 and 1956, His Excellency had reserved for the signification of Her Majesty's pleasure the following Bills:- (i) Military Manoeuvres (Amendment) Bill; (ii) Malayan Auxiliary Air Force (Amendment) Bill. The second message also dated the 18th June, 1958, states that, in accordance with the provisions of section 62 (2) of the Singapore Colony Orders in Council, 1955 and 1956, His Excellency had that day assented to the following Bills:- (i) Betting (Amendment) Bill; (ii) Malayan Royal Naval Volunteer Reserve (Amendment) Bill.
"""
_PASSED_ON_1957_NOTICE = """\
Section Name:| ASSENTS TO BILLS PASSED
**Mr Speaker:** I have received two messages from His Excellency the Governor. The first message, dated the 12th September, 1957, informs me that, having received instructions from Her Majesty through the Secretary of State authorising him to do so, His Excellency had that day assented to the following Bills which were passed by the Legislative Assembly on the 22nd May, 1957:- (i) Singapore Military Forces (Amendment) Bill.
"""
_MESSAGE_1956_NOTICE = """\
Section Name:| ASSENTS TO BILLS PASSED
**Mr Speaker:** I have received a message from His Excellency the Governor dated 10th October, 1956, informing me that His Excellency has, in accordance with the provisions of Section 62 (2) of the Singapore Colony Order in Council, 1955, assented to the following Bills: (i) Minor Offences (Amendment) Bill; (ii) Public Trustee (Amendment) Bill.
"""
_SEVERAL_MESSAGES_1957_NOTICE = """\
Section Name:| ASSENTS TO BILLS PASSED
**Mr Speaker:** I have received three messages from His Excellency the Governor dated 10th, 13th and 18th December, 1956, respectively informing me that His Excellency has assented to the following Bills: i) Prisons (Amendment) Bill; ii) Public Service Commission Bill
"""
# NOTE: trimmed from report 41286
_UNDATED_MESSAGES_1956_NOTICE = """\
Section Name:| ASSENTS TO BILLS PASSED
**Mr Speaker:** I have received two messages from His Excellency the Governor informing me that His Excellency has, in accordance with the provisions of Section 62 (2) of the Singapore Colony Order in Council, 1955, assented to the following Bills: (i) City Council Elections (Temporary Provisions) (Amendment) Bill. (ii) Hotels (Amendment) Bill,
"""
_UNDATED_RESERVED_NOTICE = """\
Section Name:| ASSENTS TO BILLS PASSED
**Mr Speaker:** I have received a message from His Excellency the Governor informing me that His Excellency has reserved for the signification of Her Majesty's pleasure the following Bills: (i) Hotels (Amendment) Bill.
"""
_DATE_COLUMN_1959_NOTICE = """\
Section Name:| ASSENTS TO BILLS PASSED
following is the information as to assents to Bills passed by the Assembly.
        Date of Assent
    (i)   Merchant Shipping (Amendment) Bill                 21st March, 1959.
    (ii)   Laws of Singapore (Miscellaneous
        Amendments) Bill 23rd March, 1959.
"""
_LIST_1993_NOTICE = """\
Section Name:| ASSENTS TO BILLS PASSED
The following Bills were assented to by the President of the Republic of Singapore on the dates stated:

31st March, 1993

(i) Civil Law (Amendment) Bill 1993; and

(ii) Presidential Elections (Amendment) Bill 1993.

| TAN SOO KHOON
| _Speaker_
"""
# NOTE: trimmed from report 38818
_UNSPACED_NUMERAL_1962_NOTICE = """\
Section Name:| ASSENTS TO BILLS PASSED
**Mr Speaker:** I have to report that I have been informed by His Excellency the Yang di-Pertuan Negara that on the 20th day of March, 1962, he assented to the following Bills:- (i) The Singapore Military Forces (Amendment) Bill; (ii) The Diphtheria Immunisation (Amendment) Bill; (iii)The Minor Offences (Amendment) Bill; (iv) The Legislative Assembly (Privileges, Immunities and Powers) Bill.
"""
_UNSPACED_NUMBERED_TITLE_NOTICE = """\
Section Name:| ASSENTS TO BILLS PASSED
The following Bills were assented to by the President of the Republic of Singapore on the date stated: 21 August 2001 (i) Patents (Amendment) Bill; and (ii) Road Traffic (No. 2)Amendment Bill.
"""
# NOTE: trimmed from report 41659
_LONG_TITLE_1955_NOTICE = """\
Section Name:| ASSENTS TO BILLS PASSED
**Mr Speaker:** I have received a message from His Excellency the Governor in connection with Bills which have been passed by the Assembly. It is dated 31st August, 1955, and is addressed to me.

"Sir,

I have the honour to inform you that in accordance with the provisions of Section 62 (2) of the Singapore Colony Order in Council, 1955, I have this day assented to the Bills intituled: -

(i) "An Ordinance to make provision for the authorisation of measures for the control of traffic, at places where children cross roads on their way to or from school, by persons other than police officers."

(ii) "An Ordinance to amend the Nurses Registration Ordinance, 1949 (No. 3 of 1949)."
I have the honour to be,
Sir,
Your obedient servant,
R. B. BLACK,
Governor."
"""
# NOTE: trimmed from report 41437
_RECEIVED_1955_NOTICE = """\
Section Name:| ASSENTS TO BILLS PASSED
**Mr Speaker:** On the 29th of November, 1955, I received a message from the Governor's Deputy in connection with Bills which have been passed by the Assembly. This is the message: "Sir, I have the honour to inform you that in accordance with the provisions of Section 62 (2) of the Singapore Colony Order in Council, 1955, I have this day assented to the Bills intituled: - (i) An Ordinance to increase the rates of Estate Duty. (ii) An Ordinance to consolidate and amend the law relating to labour. I have the honour to be, Sir, Your obedient servant, (Sd.) JOHN D. HIGHAM, Governor's Deputy."
"""
# NOTE: trimmed from report 41174
_REFERENCE_1956_NOTICE = """\
Section Name:| ASSENTS TO BILLS PASSED
**Mr Speaker:** The second message is dated 16th May, 1956: "Sir, With reference to your S/LA 6/55 Pt. II (28) of 27th March, 1956, I have the honour to inform you that, having received instructions from Her Majesty through the Secretary of State authorising me so to do, I have this day assented to the Bill, passed by the Legislative Assembly at its meeting on the 7th March, 1956 intituled: - "An Ordinance to make provision for the winding up of the War Damage Fund". I have the honour to be, Sir, Your obedient servant, W. A. C. GOODE, Officer Administering the Government."
"""
# NOTE: trimmed from report 41757
_FIRST_READING_1955_REPORT = """\
**First Reading** **Mr Lim Yew Hock:** Sir, I have to introduce to this Assembly a Bill intituled "An Ordinance to amend the Central Provident Fund Ordinance, 1953 (No. 34 of 1953)". **Mr Speaker:** May I have the typed copies, please? Bill read the First time. **Mr Lim Yew Hock:** Sir, under Standing Order 46, I move that the Bill intituled "An Ordinance to amend the Central Provident Fund Ordinance, 1953 (No. 34 of 1953)" be read a Second time.
"""
_SECOND_READING_REPORT = """\
**Mr Lim Yew Hock:** Sir, I beg to move, "That the Bill be now read a Second time."
"""
_REPORT_ID = 1


def _get_printed(markdown_content: str) -> list[tuple[str, date]]:
    return [
        (printed_assent.printed_title, printed_assent.assent_date)
        for printed_assent in parse_printed_assents(markdown_content)
    ]


def _build_notice_assent(
    printed_title: str, assent_date: date, notice_sitting_date: Optional[date] = None
) -> NoticeAssent:
    return NoticeAssent(
        report_id=_REPORT_ID,
        notice_sitting_date=notice_sitting_date or assent_date,
        title_key=get_printed_assent_title_key(printed_title),
        printed_assent=PrintedAssent(
            printed_title=printed_title,
            printed_date=str(assent_date),
            assent_date=assent_date,
            assent_date_kind=BillAssentDateKind.ASSENT_DAY,
        ),
    )


def _build_bill(
    bill_id: int,
    title: str,
    third_reading_dates: tuple[date, ...],
    act_publication_date: Optional[date] = None,
) -> AssentBill:
    return AssentBill(
        bill_id=bill_id,
        title_key=get_printed_assent_title_key(title),
        third_reading_dates=third_reading_dates,
        act_publication_date=act_publication_date,
    )


def test_a_list_notice_gives_each_bill_the_date_heading_above_it() -> None:
    assert _get_printed(_PENSIONS_1962_NOTICE) == [
        ("The Final Appropriation (1961) Bill", date(1962, 7, 13)),
        ("The Pensions (Amendment) Bill", date(1962, 7, 13)),
        ("The Advocates and Solicitors (Amendment) Bill", date(1962, 7, 13)),
        ("The Tariff Advisory Commission Bill", date(1962, 7, 14)),
    ]


def test_bills_reserved_for_her_majesty_are_not_read_as_assented() -> None:
    assert _get_printed(_RESERVED_1958_NOTICE) == [
        ("Betting (Amendment) Bill", date(1958, 6, 18)),
        ("Malayan Royal Naval Volunteer Reserve (Amendment) Bill", date(1958, 6, 18)),
    ]


def test_a_passing_date_is_not_read_as_the_assent_date() -> None:
    printed_assents = parse_printed_assents(_PASSED_ON_1957_NOTICE)

    assert [
        (printed_assent.printed_title, printed_assent.assent_date)
        for printed_assent in printed_assents
    ] == [("Singapore Military Forces (Amendment) Bill", date(1957, 9, 12))]
    assert printed_assents[0].assent_date_kind == BillAssentDateKind.ASSENT_DAY


def test_a_message_date_with_no_assent_day_is_marked_as_the_message_day() -> None:
    printed_assents = parse_printed_assents(_MESSAGE_1956_NOTICE)

    assert [printed_assent.assent_date_kind for printed_assent in printed_assents] == [
        BillAssentDateKind.MESSAGE_DAY,
        BillAssentDateKind.MESSAGE_DAY,
    ]
    assert printed_assents[0].printed_date == "10th October, 1956"


def test_several_message_days_for_one_list_give_no_assent() -> None:
    assert parse_printed_assents(_SEVERAL_MESSAGES_1957_NOTICE) == []


def test_a_numeral_printed_without_a_space_before_the_title_starts_it() -> None:
    assert _get_printed(_UNSPACED_NUMERAL_1962_NOTICE) == [
        ("The Singapore Military Forces (Amendment) Bill", date(1962, 3, 20)),
        ("The Diphtheria Immunisation (Amendment) Bill", date(1962, 3, 20)),
        ("The Minor Offences (Amendment) Bill", date(1962, 3, 20)),
        (
            "The Legislative Assembly (Privileges, Immunities and Powers) Bill",
            date(1962, 3, 20),
        ),
    ]


def test_a_number_closed_without_a_space_inside_a_title_does_not_start_it() -> None:
    assert _get_printed(_UNSPACED_NUMBERED_TITLE_NOTICE) == [
        ("Patents (Amendment) Bill", date(2001, 8, 21)),
        ("Road Traffic (No. 2)Amendment Bill", date(2001, 8, 21)),
    ]


def _get_undated(
    markdown_content: str, notice_sitting_date: date
) -> list[tuple[BillAssentRefusalReason, str, date]]:
    return [
        (
            undated_printed_assent.reason,
            undated_printed_assent.printed_assent.printed_title,
            undated_printed_assent.printed_assent.assent_date,
        )
        for undated_printed_assent in parse_undated_printed_assents(
            markdown_content, notice_sitting_date
        )
    ]


def test_several_message_days_date_each_line_by_the_latest_day() -> None:
    assert _get_undated(_SEVERAL_MESSAGES_1957_NOTICE, date(1957, 1, 9)) == [
        (
            BillAssentRefusalReason.SEVERAL_MESSAGE_DAYS,
            "Prisons (Amendment) Bill",
            date(1956, 12, 18),
        ),
        (
            BillAssentRefusalReason.SEVERAL_MESSAGE_DAYS,
            "Public Service Commission Bill",
            date(1956, 12, 18),
        ),
    ]


def test_a_notice_printing_no_date_dates_each_line_by_its_sitting() -> None:
    assert _get_undated(_UNDATED_MESSAGES_1956_NOTICE, date(1956, 8, 29)) == [
        (
            BillAssentRefusalReason.NO_ASSENT_DATE_PRINTED,
            "City Council Elections (Temporary Provisions) (Amendment) Bill",
            date(1956, 8, 29),
        ),
        (
            BillAssentRefusalReason.NO_ASSENT_DATE_PRINTED,
            "Hotels (Amendment) Bill",
            date(1956, 8, 29),
        ),
    ]
    assert parse_printed_assents(_UNDATED_MESSAGES_1956_NOTICE) == []


@pytest.mark.parametrize(
    "markdown_content",
    [_PENSIONS_1962_NOTICE, _UNDATED_RESERVED_NOTICE],
    ids=["dated", "reserved"],
)
def test_a_dated_or_reserved_line_is_not_undated(markdown_content: str) -> None:
    assert parse_undated_printed_assents(markdown_content, date(1962, 9, 5)) == []


def test_an_undated_line_names_the_bill_read_before_its_latest_day() -> None:
    undated_printed_assent = parse_undated_printed_assents(
        _SEVERAL_MESSAGES_1957_NOTICE, date(1957, 1, 9)
    )[0]

    refusal = get_undated_assent_refusal(
        undated_printed_assent.reason,
        NoticeAssent(
            report_id=_REPORT_ID,
            notice_sitting_date=date(1957, 1, 9),
            title_key=get_printed_assent_title_key(
                undated_printed_assent.printed_assent.printed_title
            ),
            printed_assent=undated_printed_assent.printed_assent,
        ),
        [
            _build_bill(80, "PRISONS (AMENDMENT) BILL", (date(1956, 12, 5),)),
            _build_bill(30, "PRISONS (AMENDMENT) BILL", (date(1956, 3, 1),)),
            _build_bill(120, "PRISONS (AMENDMENT) BILL", (date(1957, 3, 1),)),
        ],
    )

    assert refusal.reason == BillAssentRefusalReason.SEVERAL_MESSAGE_DAYS
    assert refusal.bill_ids == (80,)


def test_a_date_of_assent_column_gives_each_bill_the_date_after_it() -> None:
    assert _get_printed(_DATE_COLUMN_1959_NOTICE) == [
        ("Merchant Shipping (Amendment) Bill", date(1959, 3, 21)),
        ("Laws of Singapore (Miscellaneous Amendments) Bill", date(1959, 3, 23)),
    ]


def test_a_title_holding_presidential_is_read() -> None:
    assert _get_printed(_LIST_1993_NOTICE) == [
        ("Civil Law (Amendment) Bill 1993", date(1993, 3, 31)),
        ("Presidential Elections (Amendment) Bill 1993", date(1993, 3, 31)),
    ]


def test_the_1962_pensions_assent_goes_to_no_bill() -> None:
    notice_assents = [
        _build_notice_assent(printed_assent.printed_title, printed_assent.assent_date)
        for printed_assent in parse_printed_assents(_PENSIONS_1962_NOTICE)
    ]
    first_pensions_bill = _build_bill(408, "PENSIONS (AMENDMENT) BILL", ())
    second_pensions_bill = _build_bill(
        414, "PENSIONS (AMENDMENT NO. 2) BILL", (date(1962, 7, 6),)
    )

    bill_assent_matching = get_bill_assent_matching(
        notice_assents, [first_pensions_bill, second_pensions_bill]
    )

    assert bill_assent_matching.matches == []
    assert [
        (refusal.reason, refusal.notice_assent.printed_assent.printed_title)
        for refusal in bill_assent_matching.refusals
        if "Pensions" in refusal.notice_assent.printed_assent.printed_title
    ] == [
        (BillAssentRefusalReason.NO_BILL_PASSED_BEFORE, "The Pensions (Amendment) Bill")
    ]


def test_an_unprinted_numbered_sibling_refuses_the_older_bill() -> None:
    bill_assent_matching = get_bill_assent_matching(
        [_build_notice_assent("The Road Traffic (Amendment) Bill", date(2003, 1, 30))],
        [
            _build_bill(1860, "ROAD TRAFFIC (AMENDMENT) BILL", (date(2002, 7, 23),)),
            _build_bill(
                1885, "ROAD TRAFFIC (AMENDMENT NO. 2) BILL", (date(2003, 1, 25),)
            ),
        ],
    )

    assert bill_assent_matching.matches == []
    assert [refusal.reason for refusal in bill_assent_matching.refusals] == [
        BillAssentRefusalReason.NUMBERED_SIBLING_UNPRINTED
    ]


def test_a_printed_numbered_sibling_leaves_the_match() -> None:
    bill_assent_matching = get_bill_assent_matching(
        [
            _build_notice_assent("Customs (Amendment) Bill", date(1991, 3, 23)),
            _build_notice_assent("Customs (Amendment No. 2) Bill", date(1991, 3, 23)),
        ],
        [
            _build_bill(1423, "CUSTOMS (AMENDMENT) BILL", (date(1991, 3, 15),)),
            _build_bill(1428, "CUSTOMS (AMENDMENT NO. 2) BILL", (date(1991, 3, 22),)),
        ],
    )

    assert sorted(match.bill_id for match in bill_assent_matching.matches) == [
        1423,
        1428,
    ]


def test_two_bills_whose_first_line_is_the_same_take_neither() -> None:
    bill_assent_matching = get_bill_assent_matching(
        [_build_notice_assent("Supplementary Supply Bill", date(1970, 7, 2))],
        [
            _build_bill(1, "SUPPLEMENTARY SUPPLY BILL", (date(1970, 3, 30),)),
            _build_bill(2, "SUPPLEMENTARY SUPPLY BILL", (date(1970, 6, 26),)),
        ],
    )

    assert bill_assent_matching.matches == []
    assert bill_assent_matching.refusals[0].reason == (
        BillAssentRefusalReason.SEVERAL_BILLS
    )
    assert bill_assent_matching.refusals[0].bill_ids == (1, 2)


def test_each_bill_of_one_title_takes_the_first_line_after_its_third_reading() -> None:
    bill_assent_matching = get_bill_assent_matching(
        [
            _build_notice_assent("Constitution (Amendment) Bill", date(1969, 12, 29)),
            _build_notice_assent("Constitution (Amendment) Bill", date(1970, 6, 3)),
        ],
        [
            _build_bill(669, "CONSTITUTION (AMENDMENT) BILL", (date(1969, 12, 23),)),
            _build_bill(704, "CONSTITUTION (AMENDMENT) BILL", (date(1970, 3, 17),)),
        ],
    )

    assert sorted(
        (match.bill_id, match.notice_assent.printed_assent.assent_date)
        for match in bill_assent_matching.matches
    ) == [(669, date(1969, 12, 29)), (704, date(1970, 6, 3))]


def test_an_assent_on_the_day_of_the_third_reading_is_taken() -> None:
    bill_assent_matching = get_bill_assent_matching(
        [_build_notice_assent("Supply Bill", date(1985, 3, 29))],
        [_build_bill(1239, "SUPPLY BILL", (date(1985, 3, 29),))],
    )

    assert [match.bill_id for match in bill_assent_matching.matches] == [1239]


def test_a_third_reading_after_the_assent_date_takes_no_assent() -> None:
    bill_assent_matching = get_bill_assent_matching(
        [_build_notice_assent("Supply Bill", date(1985, 3, 28))],
        [_build_bill(1239, "SUPPLY BILL", (date(1985, 3, 29),))],
    )

    assert bill_assent_matching.matches == []


def test_an_assent_after_its_act_was_published_is_refused() -> None:
    bill_assent_matching = get_bill_assent_matching(
        [_build_notice_assent("Road Traffic (Amendment) Bill", date(2003, 1, 30))],
        [
            _build_bill(
                1860,
                "ROAD TRAFFIC (AMENDMENT) BILL",
                (date(2002, 12, 23),),
                act_publication_date=date(2002, 8, 9),
            )
        ],
    )

    assert [refusal.reason for refusal in bill_assent_matching.refusals] == [
        BillAssentRefusalReason.ASSENT_AFTER_ACT_PUBLISHED
    ]


def test_an_act_numbered_in_the_year_before_its_assent_keeps_the_assent() -> None:
    bill_assent_matching = get_bill_assent_matching(
        [
            _build_notice_assent(
                "Statutes (Miscellaneous Amendments) Bill", date(1987, 1, 14)
            )
        ],
        [
            _build_bill(
                1285,
                "STATUTES (MISCELLANEOUS AMENDMENTS) BILL",
                (date(1986, 12, 9),),
                act_publication_date=date(1987, 1, 23),
            )
        ],
    )

    assert [match.bill_id for match in bill_assent_matching.matches] == [1285]


def test_an_assent_far_from_its_notice_is_refused() -> None:
    bill_assent_matching = get_bill_assent_matching(
        [
            _build_notice_assent(
                "Banking Bill", date(1961, 1, 18), notice_sitting_date=date(1962, 1, 19)
            )
        ],
        [_build_bill(397, "BANKING BILL", (date(1960, 12, 21),))],
    )

    assert bill_assent_matching.matches == []
    assert [refusal.reason for refusal in bill_assent_matching.refusals] == [
        BillAssentRefusalReason.ASSENT_DATE_FAR_FROM_NOTICE
    ]


@pytest.mark.parametrize("year_shift", [-1, 1, -2])
def test_a_misprinted_year_puts_no_line_on_the_neighbouring_bill(
    year_shift: int,
) -> None:
    supply_years = (1984, 1985, 1986, 1987)
    supply_bills = [
        _build_bill(year, "SUPPLY BILL", (date(year, 3, 29),)) for year in supply_years
    ]

    def build_notice_assents(printed_year_shift: int) -> list[NoticeAssent]:
        return [
            _build_notice_assent(
                "Supply Bill",
                date(year + printed_year_shift, 3, 30),
                notice_sitting_date=date(year, 4, 10),
            )
            for year in supply_years
        ]

    assert sorted(
        match.bill_id
        for match in get_bill_assent_matching(
            build_notice_assents(0), supply_bills
        ).matches
    ) == list(supply_years)
    assert (
        get_bill_assent_matching(build_notice_assents(year_shift), supply_bills).matches
        == []
    )


def test_a_message_naming_bills_by_long_title_gives_each_its_line() -> None:
    printed_assents = parse_printed_long_title_assents(_LONG_TITLE_1955_NOTICE)

    assert [
        (printed_assent.printed_title, printed_assent.assent_date)
        for printed_assent in printed_assents
    ] == [
        (
            "An Ordinance to make provision for the authorisation of measures for the control of traffic, at places where children cross roads on their way to or from school, by persons other than police officers",
            date(1955, 8, 31),
        ),
        (
            "An Ordinance to amend the Nurses Registration Ordinance, 1949 (No. 3 of 1949)",
            date(1955, 8, 31),
        ),
    ]
    assert {printed_assent.assent_date_kind for printed_assent in printed_assents} == {
        BillAssentDateKind.ASSENT_DAY
    }


def test_the_day_a_message_was_received_is_marked_as_the_message_day() -> None:
    printed_assents = parse_printed_long_title_assents(_RECEIVED_1955_NOTICE)

    assert [
        (printed_assent.assent_date, printed_assent.assent_date_kind)
        for printed_assent in printed_assents
    ] == [(date(1955, 11, 29), BillAssentDateKind.MESSAGE_DAY)] * 2


def test_the_date_of_a_letter_the_message_cites_is_not_the_assent_date() -> None:
    assert [
        (printed_assent.assent_date, printed_assent.assent_date_kind)
        for printed_assent in parse_printed_long_title_assents(_REFERENCE_1956_NOTICE)
    ] == [(date(1956, 5, 16), BillAssentDateKind.ASSENT_DAY)]


def test_the_long_title_comes_from_the_first_report_printing_a_first_reading() -> None:
    assert get_first_reading_long_title_key(
        [_SECOND_READING_REPORT, _FIRST_READING_1955_REPORT]
    ) == get_long_title_key(
        "An Ordinance to amend the Central Provident Fund Ordinance, 1953"
    )


def test_two_long_titles_before_the_first_reading_give_none() -> None:
    assert (
        get_first_reading_long_title_key(
            [
                'Bills intituled "to amend the Poisons Ordinance" and '
                '"to amend the Income Tax Ordinance" read the First time.'
            ]
        )
        is None
    )


def _build_long_title_notice_assent(long_title: str, assent_date: date) -> NoticeAssent:
    return NoticeAssent(
        report_id=_REPORT_ID,
        notice_sitting_date=assent_date,
        title_key=get_long_title_key(long_title),
        printed_assent=PrintedAssent(
            printed_title=long_title,
            printed_date=str(assent_date),
            assent_date=assent_date,
            assent_date_kind=BillAssentDateKind.ASSENT_DAY,
        ),
    )


def _build_long_title_bill(
    bill_id: int,
    long_title: str,
    first_sitting_date: date,
    third_reading_dates: tuple[date, ...],
) -> LongTitleBill:
    return LongTitleBill(
        bill_id=bill_id,
        long_title_key=get_long_title_key(long_title),
        first_sitting_date=first_sitting_date,
        third_reading_dates=third_reading_dates,
    )


_CIVIL_LAW_LONG_TITLE = "An Ordinance to amend the Civil Law Ordinance (Chapter 42)"


def test_a_long_title_goes_to_the_one_bill_read_before_the_assent() -> None:
    long_title_assent_matching = get_long_title_assent_matching(
        [_build_long_title_notice_assent(_CIVIL_LAW_LONG_TITLE, date(1955, 10, 18))],
        [
            _build_long_title_bill(
                21, _CIVIL_LAW_LONG_TITLE, date(1955, 9, 21), (date(1955, 10, 12),)
            ),
            _build_long_title_bill(
                92, _CIVIL_LAW_LONG_TITLE, date(1956, 11, 5), (date(1957, 1, 9),)
            ),
        ],
        set(),
    )

    assert [match.bill_id for match in long_title_assent_matching.matches] == [21]


def test_a_long_title_two_bills_printed_before_the_assent_takes_neither() -> None:
    long_title_assent_matching = get_long_title_assent_matching(
        [_build_long_title_notice_assent(_CIVIL_LAW_LONG_TITLE, date(1955, 10, 18))],
        [
            _build_long_title_bill(
                21, _CIVIL_LAW_LONG_TITLE, date(1955, 9, 21), (date(1955, 10, 12),)
            ),
            _build_long_title_bill(
                92, _CIVIL_LAW_LONG_TITLE, date(1955, 9, 20), (date(1955, 10, 12),)
            ),
        ],
        set(),
    )

    assert long_title_assent_matching.matches == []
    assert [
        (refusal.reason, refusal.bill_ids)
        for refusal in long_title_assent_matching.refusals
    ] == [(BillAssentRefusalReason.LONG_TITLE_OF_SEVERAL_BILLS, (21, 92))]


def test_a_long_title_on_a_bill_without_a_third_reading_is_refused() -> None:
    long_title = (
        "An Ordinance to declare and define certain powers of the Legislative Assembly"
    )
    long_title_assent_matching = get_long_title_assent_matching(
        [_build_long_title_notice_assent(long_title, date(1955, 11, 3))],
        [_build_long_title_bill(1, long_title, date(1955, 4, 26), ())],
        set(),
    )

    assert [refusal.reason for refusal in long_title_assent_matching.refusals] == [
        BillAssentRefusalReason.LONG_TITLE_BILL_NOT_PASSED_BEFORE
    ]


def test_a_long_title_on_a_bill_a_title_line_took_is_refused() -> None:
    long_title_assent_matching = get_long_title_assent_matching(
        [_build_long_title_notice_assent(_CIVIL_LAW_LONG_TITLE, date(1955, 10, 18))],
        [
            _build_long_title_bill(
                21, _CIVIL_LAW_LONG_TITLE, date(1955, 9, 21), (date(1955, 10, 12),)
            )
        ],
        {21},
    )

    assert [refusal.reason for refusal in long_title_assent_matching.refusals] == [
        BillAssentRefusalReason.LONG_TITLE_BILL_TAKEN
    ]


# NOTE: trimmed from the a2b list of the sitting of 3 April 2017
_A2B_2017_ITEMS = [
    SittingA2bItem(
        date="13 March 2017",
        bill=" i. International Enterprise Singapore Board (Amendment) Bill",
    ),
    SittingA2bItem(date=None, bill=" ii. Parks and Trees (Amendment) Bill"),
    SittingA2bItem(date=None, bill=" iii. Planning (Amendment) Bill"),
    SittingA2bItem(date="20 March 2017", bill=" i. Stamp Duties (Amendment) Bill"),
    SittingA2bItem(date="27 March 2017", bill=" i. Trustees (Amendment) Bill"),
]


def test_an_a2b_line_with_no_date_takes_the_date_of_the_line_above_it() -> None:
    a2b_assents = parse_a2b_assents(_A2B_2017_ITEMS, date(2017, 4, 3))

    assert [
        (
            printed_assent.printed_title,
            printed_assent.printed_date,
            printed_assent.assent_date,
            printed_assent.assent_date_kind,
        )
        for printed_assent in a2b_assents.printed_assents
    ] == [
        (
            "International Enterprise Singapore Board (Amendment) Bill",
            "13 March 2017",
            date(2017, 3, 13),
            BillAssentDateKind.ASSENT_DAY,
        ),
        (
            "Parks and Trees (Amendment) Bill",
            "",
            date(2017, 3, 13),
            BillAssentDateKind.ASSENT_DAY,
        ),
        (
            "Planning (Amendment) Bill",
            "",
            date(2017, 3, 13),
            BillAssentDateKind.ASSENT_DAY,
        ),
        (
            "Stamp Duties (Amendment) Bill",
            "20 March 2017",
            date(2017, 3, 20),
            BillAssentDateKind.ASSENT_DAY,
        ),
        (
            "Trustees (Amendment) Bill",
            "27 March 2017",
            date(2017, 3, 27),
            BillAssentDateKind.ASSENT_DAY,
        ),
    ]
    assert a2b_assents.undated_printed_assents == []


@pytest.mark.parametrize(
    "a2b_items",
    [
        [SittingA2bItem(date=None, bill=" i. Parks and Trees (Amendment) Bill")],
        [
            SittingA2bItem(date="13 March 2017", bill=" i. Planning (Amendment) Bill"),
            SittingA2bItem(date=None, bill=" i. Parks and Trees (Amendment) Bill"),
        ],
        [
            SittingA2bItem(
                date="31 February 2017", bill=" i. Planning (Amendment) Bill"
            ),
            SittingA2bItem(date=None, bill=" ii. Parks and Trees (Amendment) Bill"),
        ],
        [
            SittingA2bItem(date="  ", bill=" i. Planning (Amendment) Bill"),
            SittingA2bItem(date=None, bill=" ii. Parks and Trees (Amendment) Bill"),
        ],
    ],
    ids=["first line", "new list with no date", "unreadable date", "blank string"],
)
def test_an_a2b_line_with_no_date_to_take_gives_no_assent(
    a2b_items: list[SittingA2bItem],
) -> None:
    a2b_assents = parse_a2b_assents(a2b_items, date(2017, 4, 3))

    assert all(
        printed_assent.printed_title != "Parks and Trees (Amendment) Bill"
        for printed_assent in a2b_assents.printed_assents
    )
    assert [
        (
            undated_printed_assent.reason,
            undated_printed_assent.printed_assent.printed_title,
            undated_printed_assent.printed_assent.assent_date,
        )
        for undated_printed_assent in a2b_assents.undated_printed_assents
        if undated_printed_assent.printed_assent.printed_title
        == "Parks and Trees (Amendment) Bill"
    ] == [
        (
            BillAssentRefusalReason.NO_ASSENT_DATE_PRINTED,
            "Parks and Trees (Amendment) Bill",
            date(2017, 4, 3),
        )
    ]


@pytest.mark.parametrize(
    "printed_title",
    ["Supply Bill*", "Supply Bill *", "Supply Bill**"],
)
def test_an_a2b_title_key_drops_a_trailing_footnote_asterisk(
    printed_title: str,
) -> None:
    assert get_a2b_assent_title_key(printed_title) == get_printed_assent_title_key(
        "Supply Bill"
    )


def test_a_text_line_title_key_keeps_a_trailing_asterisk() -> None:
    assert get_printed_assent_title_key("Supply Bill*") != get_printed_assent_title_key(
        "Supply Bill"
    )

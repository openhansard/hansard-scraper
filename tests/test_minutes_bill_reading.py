from services.minutes_bill_reading import MinutesBillReading, get_minutes_bill_readings


def test_each_numbered_bill_item_keeps_its_own_readings() -> None:
    assert get_minutes_bill_readings(
        "10  Criminal Law (Miscellaneous Amendments) Bill – read a second time and"
        " committed to a Committee of the whole House.   The House immediately"
        " resolved itself into a Committee on the Bill – (Minister for Home"
        " Affairs).   (In the Committee)   Clauses 1 to 42 inclusive agreed to."
        "   Bill to be reported.   Bill reported, without amendment; read a third"
        " time. 11  Copyright Bill – read a second time and committed to a"
        " Committee of the whole House."
    ) == [
        MinutesBillReading(
            printed_title="Criminal Law (Miscellaneous Amendments) Bill",
            title_key="criminallawmiscellaneousamendmentsbill",
            is_first_reading=False,
            is_third_reading=True,
        ),
        MinutesBillReading(
            printed_title="Copyright Bill",
            title_key="copyrightbill",
            is_first_reading=False,
            is_third_reading=False,
        ),
    ]


def test_a_first_reading_and_a_second_and_third_reading_are_read() -> None:
    assert [
        (
            bill_reading.printed_title,
            bill_reading.is_first_reading,
            bill_reading.is_third_reading,
        )
        for bill_reading in get_minutes_bill_readings(
            '5 Second Supplementary Supply (FY 2021) Bill – "to make supplementary'
            " provision\" – President's recommendation signified and Bill presented"
            " by the Second Minister for Finance; read the first time; to be read a"
            " second time after the conclusion of proceedings. 2 Supply Bill –"
            " (Second Minister for Finance) – read a second and third time pursuant"
            " to Standing Order No. 93."
        )
    ] == [
        ("Second Supplementary Supply (FY 2021) Bill", True, False),
        ("Supply Bill", False, True),
    ]


def test_the_2005_layout_with_a_bracket_for_a_dash_is_read() -> None:
    assert [
        (bill_reading.printed_title, bill_reading.is_third_reading)
        for bill_reading in get_minutes_bill_readings(
            "Resolution reported and agreed to. \x07\x07Trust Companies Bill, ( read a"
            " second time and committed to a Committee of the whole House. The House"
            " immediately resolved itself into a Committee on the Bill, ( (Minister"
            " for Education). Bill reported, without amendment; read a third time."
            " Civil List, ( (Acting Second Minister for Finance)"
        )
    ] == [("Trust Companies Bill", True)]


def test_a_page_header_a_symbol_dash_and_split_words_do_not_hide_a_reading() -> None:
    assert [
        (bill_reading.printed_title, bill_reading.is_third_reading)
        for bill_reading in get_minutes_bill_readings(
            "No. 24 9 APRIL 2012 155 3 Public Utilities (Amendment) Bill \uf02d read a"
            " second time and committed to a Committee of the whole House. The Hous e"
            " immediate ly resolved itself into a Committe e on the Bill. Bill"
            " reported, without amendment; read a thir d time."
        )
    ] == [("Public Utilities (Amendment) Bill", True)]


def test_a_motion_for_the_third_reading_is_not_a_third_reading() -> None:
    assert [
        bill_reading.is_third_reading
        for bill_reading in get_minutes_bill_readings(
            "3 Constitution of the Republic of Singapore (Amendment) Bill – Bill"
            ' reported, without amendment. Motion made and Question proposed, "That'
            ' the Bill be now read a third time.". On Question put, a division was'
            " taken."
        )
    ] == [False]

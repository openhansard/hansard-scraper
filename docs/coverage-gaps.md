# Coverage gaps

This page lists gaps between SPRS and the database, for the whole corpus up to the cutoff of 15 April 2025, the end of Parliament 14. Checked on 17 October 2026 against `hansard_replica`, the local replica, which equalled production by table hashes after round 8. The third audit ([north-star-audit-2026-10-17.md](report/north-star-audit-2026-10-17.md)) crawled every month; the windows below were crawled again with `gateway/hansard_search.py`, and every record was requested again from `getHansardTopic`.

## Hits SPRS listed that were not stored: 37

All 37 are older-system hits whose sittings are stored. `scripts/apply_coverage_refill.py` fetched each one, parsed it with the current parser, and stored it on production and the replica: 37 reports and 816 speech rows, 45 of them with no speaker. Stage 8, the speaker-linking stage, linked all 771 others. The two databases hash equal after the write.

| Sitting date | Hits | Report types |
|---|---|---|
| 22 Nov 2010 | 1 | oral answer |
| 17, 20, and 21 Oct 2011 | 3 | motion, oral answer, and debate on the President's Address |
| 21 Nov 2011 | 23 | 12 written answers, 5 `written-answer-na`, 2 oral answers, 2 bill introductions, a bill, and a clarification |
| 22 Nov 2011 | 10 | 5 oral answers, 2 bills, 2 written answers, and 1 `written-answer-na` |

The third audit counted 24 hits on 21 November and 9 on 22 November; the crawl of 17 October 2026 at 22:40 gives 23 and 10.

## Hits the search counts but never returns: 6

The engine's total for a window is higher than the distinct hits it returns, after 25 passes over every page. Checked again on 17 October 2026 with the same result.

| Window | Engine total | Returned | Short by |
|---|---|---|---|
| April 1963 | 101 | 100 | 1 |
| October 2003 | 47 | 43 | 4 |
| September 2013 | 108 | 107 | 1 |

## Stored records SPRS no longer lists: 7

The database keeps them. `bill-intro-1318#` and `ministerial-statement-1902#` were removed, because the same items are stored under the new ids `budget-1318#` and `clarification-1902#`. The seven are `oral-answer-1730#`, five `written-statement-` ids from 2022 to 2025, and one 1970 budget id.

## Records with no text

16 stored reports other than `atbp` (Assent to Bills Passed) have no text, and all 16 are source failures. A 19th, report 20612, was refetched with the 37 hits above: 48,228 characters and 75 speech rows. The named list is Appendix A of the [data loss register](data-loss-register.md).

## The end date

`settings.search_to_date` stopped at 8 April 2025, 7 days short of the cutoff. SPRS lists no hit from 9 to 15 April 2025, so no record is missing from that week.

## Recorded dissents before 18 August 2015

`recorded_dissent` holds a Hansard row only where the Hansard prints a list of the Members who rose, as a procedural row ("Hon Members Mr Low Thia Khiang, Ms Sylvia Lim, ... rose for their dissent to be recorded.") or in brackets ("[_Hon. Member Mr Low Thia Khiang stood up to indicate his dissent._]"). The first such list is on 18 October 2010, and they are printed as a matter of course from 18 August 2015, when the Speaker said that "Individual Members of the Workers' Party will have to express their abstention" after the party had asked as a party on 14 July 2015. Before that, a Member mostly asked in their own words, and the Hansard printed the request as a speech, with no list: "Sir, can you record one abstention?" (Mr Chiam See Tong, 18 January 1989), "Mr Speaker, please record my "nay"." (Mr Christopher de Souza, 24 March 2009). No fixed rule reads these, so they are a known gap and not a hand list (ruling of 3 December 2026).

The right to have a dissent recorded is older than the stored record. On 18 March 1986 the Speaker told Mr Chiam See Tong "We will record you as having said Nay". The Standing Orders changes moved on 31 August 1987 added that "No division shall be taken unless at least five Members rise" (now Standing Order 63(1)) and kept the dissent as the way a smaller group puts a No on record. A search of the speech rows before 18 August 2015 shorter than 300 characters, for "dissent", "dissenting", "abstain", "abstention" or "nay" with "record", checked on 10 December 2026 against the drill copy (`hansard_restore_drill`), finds requests or the Chair's offer in 9 sittings: 10 April 1969, 18 March 1986, 18 January 1989, 1 November 1994, 26 November 1998, 23 October 2007, 24 March 2009, 18 October 2010 and 8 February 2013. Of these, only 18 October 2010 also prints a named list, which is stored. A request worded otherwise, or inside a longer speech, would not show in that search.

The minutes cover part of the gap. Their text is stored from 12 January 2005, and `apply_minutes_recorded_dissents` reads the older inline wording ("Question put, and agreed to with Mr Siew Kum Hong (Nominated Member) dissenting.") from 23 October 2007 to 18 October 2010: 12 lists in 5 files. The 2 lists of 18 October 2010 pair with the Hansard lines, and the other 10 are stored as minutes-only recorded dissents. Minutes text before 2005 is not stored online, so dissents recorded from 1986 to 2004 are in neither table. Until the Standing Orders amendments of 8 May 2017, the Votes and Proceedings recorded dissents but not abstentions (Ms Grace Fu as Leader of the House, `motion-972#`), so the abstentions the Hansard lists on 18 August 2015 and 29 January 2016 have no minutes list.

The two sources do not always print the same lists. On 18 October 2010 the minutes name Ms Sylvia Lim and Mr Low Thia Khiang, and the Hansard line names only Mr Low, because Ms Lim asked in a speech. Some dates have a minutes list and no Hansard list: 14 July 2015 (before the Speaker asked for names), 14 September 2021 and 9 January 2024, where the Hansard prints the request and the Chair's reply as speeches. On 8 May 2019 the Hansard records the abstentions in the Chairman's words ("we will take it that you are abstaining on all of them"), and the minutes print 8 lists of 9 names. On 2 August 2023 the minutes print lists for two amendments, and the Hansard prints no list for either, only the Speaker's reply to the first request as a speech. Those minutes lists are stored as minutes-only recorded dissents, each with the report its item heading names (26 of 26 when the rule was written on 26 December 2026). The other way round, on 14 January 2026 the Hansard lists the Members who rose on the motion on Mr Pritam Singh, while the minutes print the decision ("Question put and agreed to.") with no names.

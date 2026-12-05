# Sample rebuild, 6 December 2026

This report records a rebuild of 59 sitting dates using the [README Setup steps](../../README.md#setup). It compares the rebuilt data with the stored production data.

## What ran

The run used a worktree of the scraper's local `master` at commit `5e3f910` and a Poetry environment matching `poetry.lock`, in place of `git clone` and `poetry install`. `docker-compose up -d` started an empty database. The README Setup commands then ran as written, except step 1, which ran once per sitting date with `SEARCH_FROM_DATE` and `SEARCH_TO_DATE` both set to that date.

The run at `5e3f910` finished all four Setup steps on 6 December 2026. Step 1 ran from 01:01 to 01:53 with 0 failed fetches. Step 2's three scripts, `script.py` and `load_party_affiliations` finished by 01:56. `load_party_affiliations` inserted 92 rows.

The Setup steps work as written only once these fixes are pushed. A clone from GitHub on 6 December 2026 still gets Setup with the five faults below.

## Dates

The 59 sitting dates fall into two groups. The stratified sample used seed `20261205` and drew two dates at random from each Parliament and SPRS system pair, giving 34 dates. SPRS is Parliament's report search system. The older system is `sprs2`; the newer system is `sprs3`. Parliament 0 is the Legislative Assembly, from 1955 to 1965. Parliament 12 spans both systems, so it has four dates.

The other 25 dates were chosen, not drawn. These are the sittings that hold the 26 reports cited by `data/party_affiliations.json`, so step 4 can resolve every citation. They are Legislative Assembly sittings from 8 February 1956 to 31 July 1963.

| Date group | Parliament | System | Sitting date | Production reports |
|---|---|---|---|---|
| Random sample | 0 | sprs2 | 1955-07-25 | 2 |
| Random sample | 0 | sprs2 | 1962-01-26 | 1 |
| Random sample | 1 | sprs2 | 1965-12-13 | 26 |
| Random sample | 1 | sprs2 | 1967-10-31 | 34 |
| Random sample | 2 | sprs2 | 1968-05-10 | 4 |
| Random sample | 2 | sprs2 | 1972-06-02 | 21 |
| Random sample | 3 | sprs2 | 1975-03-25 | 3 |
| Random sample | 3 | sprs2 | 1975-11-20 | 18 |
| Random sample | 4 | sprs2 | 1978-01-31 | 77 |
| Random sample | 4 | sprs2 | 1980-07-29 | 12 |
| Random sample | 5 | sprs2 | 1981-03-19 | 4 |
| Random sample | 5 | sprs2 | 1981-03-25 | 3 |
| Random sample | 6 | sprs2 | 1988-03-18 | 10 |
| Random sample | 6 | sprs2 | 1988-03-29 | 9 |
| Random sample | 7 | sprs2 | 1989-03-22 | 14 |
| Random sample | 7 | sprs2 | 1990-02-22 | 13 |
| Random sample | 8 | sprs2 | 1992-01-15 | 6 |
| Random sample | 8 | sprs2 | 1994-11-03 | 1 |
| Random sample | 9 | sprs2 | 1999-03-12 | 5 |
| Random sample | 9 | sprs2 | 1999-03-18 | 11 |
| Random sample | 10 | sprs2 | 2005-03-04 | 8 |
| Random sample | 10 | sprs2 | 2005-04-18 | 32 |
| Random sample | 11 | sprs2 | 2008-02-28 | 7 |
| Random sample | 11 | sprs2 | 2010-04-27 | 23 |
| Random sample | 12 | sprs2 | 2011-11-22 | 31 |
| Random sample | 12 | sprs2 | 2012-01-17 | 22 |
| Random sample | 12 | sprs3 | 2012-11-14 | 50 |
| Random sample | 12 | sprs3 | 2013-02-07 | 15 |
| Random sample | 13 | sprs3 | 2017-08-01 | 80 |
| Random sample | 13 | sprs3 | 2018-05-07 | 23 |
| Random sample | 14 | sprs3 | 2023-02-22 | 41 |
| Random sample | 14 | sprs3 | 2024-05-07 | 137 |
| Random sample | 15 | sprs3 | 2026-01-13 | 124 |
| Random sample | 15 | sprs3 | 2026-09-10 | 147 |
| Party history sources | 0 | sprs2 | 1956-02-08 | 52 |
| Party history sources | 0 | sprs2 | 1956-06-06 | 17 |
| Party history sources | 0 | sprs2 | 1956-11-06 | 3 |
| Party history sources | 0 | sprs2 | 1957-03-05 | 1 |
| Party history sources | 0 | sprs2 | 1957-09-12 | 6 |
| Party history sources | 0 | sprs2 | 1957-12-17 | 15 |
| Party history sources | 0 | sprs2 | 1958-12-12 | 12 |
| Party history sources | 0 | sprs2 | 1959-02-11 | 19 |
| Party history sources | 0 | sprs2 | 1959-03-19 | 7 |
| Party history sources | 0 | sprs2 | 1960-06-01 | 4 |
| Party history sources | 0 | sprs2 | 1960-08-03 | 31 |
| Party history sources | 0 | sprs2 | 1960-08-04 | 7 |
| Party history sources | 0 | sprs2 | 1961-07-20 | 2 |
| Party history sources | 0 | sprs2 | 1961-11-17 | 60 |
| Party history sources | 0 | sprs2 | 1961-11-20 | 14 |
| Party history sources | 0 | sprs2 | 1961-11-22 | 2 |
| Party history sources | 0 | sprs2 | 1961-11-24 | 3 |
| Party history sources | 0 | sprs2 | 1961-11-27 | 4 |
| Party history sources | 0 | sprs2 | 1961-11-28 | 5 |
| Party history sources | 0 | sprs2 | 1961-11-29 | 5 |
| Party history sources | 0 | sprs2 | 1961-12-01 | 3 |
| Party history sources | 0 | sprs2 | 1961-12-05 | 3 |
| Party history sources | 0 | sprs2 | 1961-12-20 | 8 |
| Party history sources | 0 | sprs2 | 1962-07-04 | 2 |
| Party history sources | 0 | sprs2 | 1963-07-31 | 3 |

## Setup faults and fixes

Earlier attempts found four faults. The run at `c500a89` passed steps 1 to 3 and stopped at step 4 on a fifth fault. The run described here includes all five fixes.

| Fault | Fix |
|---|---|
| Speaker scripts run as file paths failed to import project modules. | `c79939b`: run them as modules with `python -m`. |
| The compose database used a port that the write guard refuses. | `a24776d`: change the compose default and default database URL to an allowed port. |
| `data/unlabelled_speech.json` used database row ids, which a rebuild reassigns. | `9f65e6f`: key the file by SPRS report id. |
| Step 4 failed because parliament.gov.sg no longer lists A.P. Rajah. | `c500a89`: add his missing membership to `data/unscraped_members.json`. |
| `data/party_affiliations.json` cited source reports by database row id. | `5e3f910`: cite them by SPRS report id, and refuse unless each cited report is stored. |

`data/party_affiliations.json` cited 26 Hansard reports 41 times by `report.id`, a database row id that a rebuild assigns afresh. In the sample rebuild, step 4 stopped on a foreign key error because row 40719 did not exist. In a full rebuild the rows would load, and 41 party changes would cite whichever reports took those numbers.

At `5e3f910`, each span cites its source report by SPRS report id. The loader refuses to load the rows unless every cited report is stored, naming each missing report. A dry run against production planned 0 inserts, with all 92 rows already stored. Every new id points at the report production cites.

## Final comparison

Production was read with a read-only login.

| Measure | Rebuild | Stored | Match |
|---|---|---|---|
| Reports | 1,302 | 1,302 | Same reports; text differs in 1 (Parliament's edit). |
| Speech rows | 31,545 | 31,545 | Same rows and speaker links; `kind` differs in 11, transcript in 1. |
| Speech text per report | 1,299 | 1,299 | 1,298 identical. |
| Sittings | 59 | 59 | 44 identical; 14 differ only in whitespace; 1 differs in its sections (Parliament's edit). |
| Attendance rows | 3,881 | 3,881 | All identical. |
| Speakers | 1,441 | 1,440 | 1,397 identical; 43 differ in comments, one also in its Assembly flag; 1 only in the rebuild. |
| People | 574 | 574 | 573 identical; 1 holds an extra speaker row (Mrs Devan Nair). |
| Name spellings | 29 | 29 | All identical. |
| Party affiliations | 92 | 92 | All identical, including the cited source reports. |

Speaker rows found on only one side total 1 in the rebuild and 0 in production.

## Why data differs

The comparison traced differences to these eleven causes:

- Scripts outside Setup fill printed place and column numbers.
- `speech_number` is the search rank. SPRS returns reports within a sitting in an arbitrary order.
- Parliament later changed "NTUC Fairprice" to "NTUC FairPrice" in `oral-answer-3959#`, dated 13 January 2026, and in that sitting's sections.
- Current code classifies "The following Question stood in the name of" as `PROCEDURAL`; the stored rows say `UNCLASSIFIED`.
- In 14 sittings (10 May 1968 and 13 Legislative Assembly sittings from 1956 to 1963), the stored markdown splits paragraphs that current code keeps whole. With all whitespace removed, the text of each of the 14 is identical. In the 10 May 1968 sitting, the split falls at a page break.
- A.P. Rajah's Parliament 1 row now comes from `data/unscraped_members.json` with a comment. Production's older scraped row has none.
- Colonial speaker comments come from `data/colonial_la_members.json`; the stored rows predate those comments.
- parliament.gov.sg now supplies the comment "Resigned on 20 July 2026" for Muhammad Faishal Ibrahim's rows.
- Yusof bin Ishak's row now comes from `data/heads_of_state.json`. The rebuild's Assembly flag is correct and production's older row is wrong. He was Yang di-Pertuan Negara from 1959 and President from 1965 to 1970, and never held a seat.
- parliament.gov.sg now lists "Mrs Devan Nair" in Parliament 1, duplicating the hand-kept "Devan Nair, Mrs" row. This remains unresolved.
- Production holds two raw rows for some reports, with the same text at different search ranks, from its first crawl. The rebuild keeps one. This is evidence that the search order is unstable.

## Limits

No full crawl has run. Step 1 writes nothing until it has fetched every report in its window. Over the README's full range, that is one process of 28 to 36 hours, so a 403 near the end loses the whole crawl. A fetch that meets the site's bot challenge is stored with no text. A rerun skips it because the report is already stored. `scripts/apply_coverage_refill.py` fills such reports. Committing step 1 per month window is a later fix.

SPRS no longer lists 9 reports the stored database keeps. Two now appear under new ids, so a rebuild holds those two under the new ids and lacks the other 7.

Setup fills 10 of the database's 55 tables. Bills, Acts, divisions, the printed order of reports and column numbers come from scripts outside Setup, and so do the one-off fixes in `scripts/`. A rebuilt sitting lists its reports in search-rank order until the printed order is applied.

Six hand-kept files still hold database row ids. All are read outside Setup:

- `data/attendance_cleanup.json`
- `data/bill_title_corrections.json`
- `data/hand_kept_act_links.json`
- `data/hand_kept_bills.json`
- `data/hand_kept_select_committee_reports.json`
- `data/office_check_ministers.json`

Step 2 reads parliament.gov.sg's member list as it stands on the day. `data/unscraped_members.json` keeps the members the list had dropped by 5 December 2026. A member dropped later loses their speaker links in a rebuild, and step 4 stops only for a member with a party change on file.

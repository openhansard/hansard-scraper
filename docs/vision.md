# Vision

A complete, queryable record of Singapore's parliamentary proceedings, from the colonial Legislative Assembly through the present, for researchers studying political history at scale. The site built on it, openhansard.sg, is for people who read Hansard: someone who wants to find what an MP said and send it on, look up their own MP, quote a paragraph in an article, find the debates behind a provision of an Act, as a lawyer reading for its purpose does, or question the name above it (hansard `docs/user-testing.md`; a lawyer's report, 12 November 2026).

The bulk-researcher goal is partly met. The database is not published. Parliament's terms of use require written permission to reproduce its content. The project has asked Parliament for that permission. On 3 December 2026 the request was still pending. The site's `docs/corrections.md` and `docs/takedown.md` promise to take a report off the site within 2 working days of a takedown request. Researchers can build their own copy from Parliament's search system by following [Setup](../README.md#setup) in this repository's README. This builds reports and speech rows linked to the members who spoke. It also builds sittings, attendance, members, and party changes within a Parliament. Step 5 adds divisions, column numbers, and printed order. Setup does not yet build Bills and Acts. A sample rebuild on 6 December 2026 covered 59 sitting dates from an empty database. It matched the stored database for those dates (`docs/report/sample-rebuild-2026-12-06.md`). A rebuild of Parliament 0 alone on 5 December 2026 matched the stored counts. These were 3,915 reports, 277 sittings, and 12,283 attendance rows. Later on 6 December 2026 a whole-record replay ran. It copied the two raw SPRS response tables from a stored copy into an empty database. It then ran Setup and the apply scripts in `docs/scripts.md` order. It sent no request to SPRS and read parliament.gov.sg's member list once. A table-by-table comparison with the copy it replayed found exact matches in 29 of 52 tables. Every difference in the other 23 has a named cause. These include code changes after the copy, 23 held reports, older parser output never re-applied, and run timestamps. The replay re-derived the record from stored inputs. It says nothing about what a fresh crawl would build. The replay script, `rebuild.sh`, is described in [docs/rebuild.md](rebuild.md). It builds Bills and Acts too, but needs a stored copy and input folders held outside this repository. A reader without them cannot run it. The replay does not count towards the done test. This route stays outside the done tests until a whole-record rebuild from a fresh crawl matches the stored database.

## Scope

The project collects the record and sorts it so a reader can browse it, such as what a member spoke on and what they criticised in Parliament. It publishes no analysis of the record. Three kinds of analysis are out of scope even where the data would support them:

- Comparing parties with each other.
- Ranking members by a measure, such as how often they speak.
- Tracing how a member's views shifted over the years.

The test is whether a page sorts what the record prints or draws a conclusion from it. A member's speeches listed by date are in scope, and a summary of how their stand on a subject changed is not. The party breakdown of a division's vote is in scope too. It counts how each member voted, grouped by their party on the day, and draws no conclusion. The same test holds for the tables and figures files the scraper stores. A table may count within one report, sitting, division or person, as division_party_count and seat_holding do, but no table lines up members or parties on one measure across the record, because sorting it would give a ranking. Researchers who want such analysis can run it on the record themselves, which is what the bulk-researcher goal above is for.

The project is non-partisan on purpose. Its maintainers hold political views, as everyone does, and an analysis they chose to run and publish would carry those views in what it measured and how it framed the result. A reader who saw one side favoured there would have reason to doubt the record beside it. The site's colour scheme avoids party colours for the same reason (hansard `docs/palette.md`).

---

A write #N is one of the planned, rehearsed writes to the production database, numbered in the order they ran.

## Objectives

### 1. Complete corpus coverage

Fetch and store every Hansard entry published by SPRS, Parliament's Hansard site (sprs.parl.gov.sg), across all parliaments and all report types. No gaps from rate limits, format changes, or API quirks. The raw API response for every record is preserved exactly as received.

### 2. Per-utterance speaker index

Extract individual speeches from parliamentary transcripts and attribute each one to the correct speaker. Each `Speech` row is one utterance (a content line), with an `ordinal` preserving delivery order within its report. The speech table lets a researcher retrieve a speaker's speeches across the corpus in ordinal order. `Report.markdown_content` is the source of truth; speech rows form a derived index, not a line-for-line mirror.

Attribution should be as complete as the source allows. Only structurally unattributable documents, such as appendix link indexes and authorless colonial procedural orders, remain unattributed. Four structural limits apply by design:

- `Speech.speaker` may be `None` for utterances where no speaker attribution is possible. A row's `kind` says what a row with no speaker is ([ADR 0009](adr/0009-speech-kind-column.md)). The parser sets it on every row (`0969500`), and stored rows have it for every report rebuilt by write #3.
- Single-speaker documents are stored as one `Speech` row for the speaker's text rather than per-line rows. The report title is dropped from it, and procedural lines and a first reading become rows of their own with no speaker.
- Documents with multiple speakers but no bold speaker markup produce zero `Speech` rows.
- The report title, header fields, and blank lines get no `Speech` row. The parser keeps text before the first speaker as rows with no speaker under `e890946` ([ADR 0008](adr/0008-text-before-the-first-speaker-kept.md)); stored rows include it for every report rebuilt by write #3.

### 3. Rich sitting metadata

Capture every sitting's metadata: attendance, permissions to be absent, debate sections, vernacular speeches, and annexures. Both sitting date API formats are handled: the flat body of sittings before 10 September 2012, and the nested body from that date.

### 4. Speaker identity linking

Connect every speech and attendance record to a canonical speaker identity (name, party, and parliament number) sourced from parliament.gov.sg.

### 5. High-fidelity markdown

Convert HTML into readable markdown, removing html2text artifacts across the colonial, mid-era, and modern records without losing substantive content.

### 6. Parsing quality

Track parsing success rates per report type across the full corpus so regressions surface before they accumulate and improvement work is measurable.

### 7. Bills linked to their debates

Not met. Test 5's hand check has not run. The residue list holds every review item, every Supplement number with no Bill, every passed Bill with no outcome, every test 1 checkpoint miss and every test 2 miss, each with its reason: 311 facts, 30 open (18 budget reports no Supply Bill's window holds, 2 checkpoint misses, 3 test 2 misses, 3 merges no stored source confirms, 2 printed dates one field off a report, and 2 passed Bills). A target count does not decide done here, because a wrong link is worse than no link, the rule [ADR 0002](adr/0002-role-holder-attribution.md) sets for speaker links. The pipeline stores a link only when a rule shows it right and lists the rest. `scripts/list_bill_review_items.py` writes the list and tests each reason against every stored source. The objective is met when each fact is resolved by a stored source, ruled, or open for a named reason, and test 5 passes.

Group every `bill` and `bill-intro` report by Bill, linking first reading, any select committee, committee stage, and third reading. Hansard prints no Bill number, so the key is the Bill's normalised title and the sitting date, with each Bill closed at its third-reading line. Bills that no title rule can place go to the review list. The feasibility study ([bill-debate-linking-2026-11-04.md](report/bill-debate-linking-2026-11-04.md)) found that the title and date rule reproduced the hand-built links for 72 of 72 sampled bills. The daily refresh places a new Bill's reports in a Bill (`docs/refresh.md`, step 17) but sets no number or text link and links no Act. A supervised `apply_act_links` run does that, from Singapore Statutes Online (SSO) and eGazette copies fetched by hand.

The goal is to hold every Bill, meaning its Bill number and a link to its text, and link each one to its debates. Six tests apply, each reported by era (1955 to 1960, 1961 to 2005, 2006 on), and tests 1 to 5 come from [bill-linking-rules-2026-11-08.md](report/bill-linking-rules-2026-11-08.md). Each has a rule in place of a target count, and test 5 keeps its error bound.

| Test | Measure | Rule |
|---|---|---|
| 1. Bill completeness | From 1961, the Bill numbers that have a `Bill` row, out of the highest number the Bills Supplement prints in each numbering series, so a missing number counts as a gap. Numbering is annual from 1966. Before that it ran in two series that crossed years: 124 to 214 from January 1961 to July 1963 (numbers 1 to 123 predate the listing and are left out) and 1 to 70 from October 1963 to December 1965. 1955 to 1960 has no outside list, so each Bill number stored from an Act's Legislative History is a checkpoint: for the Bill numbered n, at most n - 1 Bills are first read before it and at least n up to it | A number with no `Bill` row is held by a ruling, settled by a stored source, or open with a reason. A missed checkpoint is listed |
| 2. Debate completeness | Numbered Bills whose group holds a first-reading report and, for a passed Bill, a third-reading report. Where a linked Legislative History entry prints a third-reading date, a report in the Bill's group falls on that date | A miss is settled by a stored source or listed with its reason |
| 3. Outcome resolved | Passed Bills linked to an Act, to a published Act number, to an assent notice (Hansard's Assents to Bills Passed reports) or to a repealed Act's page, or classed as supply or repeal Bills. Reported over every passed Bill and, beside it, over the passed Bills that are neither supply nor repeal | Every passed Bill without an outcome is listed with its reason |
| 4. Review list | Distinct facts on the residue list: review items, Supplement numbers with no Bill, and passed Bills with no outcome. Rows that restate one fact count once | Each fact is open, resolved by a stored source, or ruled, with its reason |
| 5. Precision | A hand-check sample of Bill numbers, groups, and Act links, with a check run once on a known-bad input | [Tier A](#measuring-progress) under 1% |
| 6. Freshness | A passed Bill's history link appears after SSO shows its amendment in force. The count starts on the day SSO shows it in force, not the day the Bill passed | "Passed, not yet in force" is a listed reason, not a miss, and so is a Bill that amends or makes an Act SSO prints as enacted, with no Legislative History. The time allowed is not set |

The review-list script measures tests 1 to 4. Test 5 runs before the objective is called met and again after each rule change. Test 6 cannot be measured yet, because no scheduled job reads SSO or the eGazette.

The bill-to-Act rules are in [bill-link-gap-2026-11-08.md](report/bill-link-gap-2026-11-08.md). A Bill may link to a published Act number (`bill.act_number`, first source value ACTS_SUPPLEMENT_LISTING) without its text or a guarantee that it is in force. A passed Bill whose Act is gone (for an amendment Bill, the Act it amended) links to the SSO page that marks that Act repealed (`bill.repealed_act_url`, source REPEALED_ACTS_LISTING), and SSO lists only Acts repealed from 1985. Each is a claim apart from a current Act's Legislative History link. Budget reports (the Budget Statement and the Committee of Supply heads) attach to the year's Supply Bill as BUDGET_DEBATE rows by a date window, as [bill-linking-build-2026-11-08.md](report/bill-linking-build-2026-11-08.md) describes. Three routes are not built: the printed-table path that would store Act numbers with book and page, the printed-bill-number fallback, which has nothing left to link since the nine history entries that print Act 22 of 2026 (Bill 17/2026) under a misprinted title became hand-kept links on 9 December 2026, and, for 1955 to 1960 only, holding a Bill that exists only in print by a citation to volume, Supplement number, and page. Current law is linked out to SSO and the eGazette, not hosted. Bills before 1961 and Acts as passed before 1985 have no free original text online, and the project will link their debates without one. Four history entries print Acts of 1961 to 1965 that the federal Parliament in Kuala Lumpur passed, so their debates are not in this record.

The tests stood as follows on production on 9 December 2026 ([review summary](figures/2026-12-09-bill-review.txt)). Production held 2,773 Bills (2,703 passed) and 2,404 assents, and a text link for 2,409 Bills: none of the 340 before 1961, 1,627 of 1,653 for 1961 to 2005, and 782 of 782 from 2006.

| Test | 1955 to 1960 | 1961 to 2005 | 2006 on |
|---|---|---|---|
| 1. Bill completeness | 2 of 96 known numbers miss the checkpoint in April 1955 to March 1959, both from 2/1955, first read a month after 3/1955; 0 of 46 in July 1959 to December 1960 | 1,647 of 1,651 (99.8%), 16 by ruling | 782 of 782 (100.0%) |
| 2. Debate completeness | 141 of 142 (99.3%) | 1,620 of 1,631 (99.3%) | 780 of 782 (99.7%) |
| 2. Printed third reading | 167 of 167 (100.0%) | 1,221 of 1,225 (99.7%), 2 misses settled | 680 of 694 (98.0%), 14 misses settled |
| 3. Outcome resolved | 316 of 325 (97.2%) | 1,593 of 1,600 (99.6%) | 777 of 778 (99.9%) |
| 4. Open facts | 8 | 21 | 1, awaiting the Gazette |

Over all eras, test 3 resolves 2,686 of 2,703 passed Bills (99.4%), and 2,503 of 2,520 that are neither supply nor repeal (99.3%). Test 4 holds 311 distinct facts from 353 rows: 30 open, 189 resolved by a stored source, and 92 ruled. Parliament's Bills Introduced page counted 782 Bills for 2006 to 2026 on 8 November 2026, and production holds 782 first read from 2006, each with its own number.

What is left:

- 17 passed Bills have no outcome (9, 7, and 1 across the three eras). For 15, a Hansard assent notice names the Bill but `apply_bill_assents` refuses the line, so no row stores the link: 9 print a title the Bill does not hold (2 renamed Bills, 2 dropped sequence numbers, 4 misprints and 1 title split across lines), 4 print no single assent date, 1 prints a date a year before its notice, and 1 prints only the long title. One awaits the Gazette (24/2026, last read 3 November 2026). The other is the Trade Unions Bill, read the third time and passed on 13 May 1960. No assent notice, Act history or repealed list names it, the Trade Unions Act's history has no 1960 law, and one secondary account says the government withdrew the Bill after it passed. The 1960 Government Gazette would settle it.
- 625 passed Bills are named in no current Act's Legislative History, and 10 of them still reach their Act through the Act's own record. 161 are Supply Bills, 19 are repeal Bills, 213 more link to the page SSO keeps for their repealed Act, and 11 passed from 4 August 2026. Of the other 221, 184 were last read before 1980, most likely for Acts repealed before 1985, the first year SSO's repealed list covers.
- Of the 13 Bills passed from 4 August 2026, 2 have a history link (17/2026 and 22/2026) and 12 hold an eGazette Acts Supplement row. The SSO copies date from 13 November 2026 and the eGazette copies from 6 December 2026. A fresh SSO read would place most of the other 11, but not 16/2026 or 19/2026, which amend Acts SSO prints as enacted, or 20/2026, which makes a new Act. None is yet listed as passed, not yet in force.
- `scripts/remove_excluded_reports.py` can hit a foreign key error on a report that has a `billreport` row.
- 3 numbered Bills miss a reading on any report date of theirs, and no stored source places it: the first readings of 179/1962 and 8/1971 print "read t-he First time" and "read the First lime", and the third reading of 18/2003 sits in a report typed `motion`.
- Known gap, not built (9 December 2026): the fragment fix joins headings and select committee motions typed `bill`, but 20 reports typed `motion`, `speaker` or `ministerial-statement` print a Bill's title and sit in no Bill, among them four Select Committee membership motions (including the GST Bill's, with 36 paragraphs). They are a different class from the headings, and no rule joins them yet.

---

## Measuring progress

The project is not done. Tests 1 to 9 pass, test 7 with a listed residue. Takedowns answer 410 by design. Test 10 is met: the 14th scheduled success in a row came on 5 November 2026, and its deliberate-failure alert test passes. Tests 11 to 13, added on 11 December 2026, cover the site. Test 11 passes on simulated sessions only, test 12 passes on upkeep and is not met on cover, and test 13 passes: every stored report served on 19 December 2026.

Rerun the checks below before claiming any objective is met, and replace the current figures when they move. Move replaced figures and write history to [figures-history.md](report/figures-history.md). The corpus held 41,801 reports when this section was written on 17 October 2026, and 46,963 on 3 December 2026.

Tier A errors corrupt the speaker index: wrong speaker, lost, duplicated, or reordered text, a chamber event credited to a speaker, or a first reading credited to its presenter ([tier definitions](speech-fidelity-stopping-rule.md#tiers)). Tier B errors break word and phrase search; Tier C errors include markup residue, headings, and time stamps.

### Next work and other gaps

Next work addresses the project's missed gaps; source limits and project choices remain separate. Rule D1 is the shared-link check in [CLAUDE.md, "Goal and how progress is measured"](../CLAUDE.md#goal-and-how-progress-is-measured): it checks where old shared links land after a write.

- The source imposes: unnamed chairs ("The Chairman" where the report gives no chair, 9,043 rows, and 67 "Mr Chairman", after the Chairman links), collective "hon. Members", bare "Mr Deputy Speaker" on two-holder days (454 rows across the table after the sitting-level links, which ADR 0002's refusals leave unlinked), annex pages that are lists of links, procedural lines with no speaker, and column markers the record skips, misprints or prints out of order (29,027 rows of Parliaments 0 to 11 with no column, 42 rows with a column that is likely misprinted and says so in a note).
- The project chose: the ADR 0001 denominator, collapsing single-speaker reports into one row, and a pass that means only that a title line was found.
- The project missed these, and they are the next work:

  1. After write #12, 19 reports kept rows from an older parser. Report 31718 left the list on 11 December 2026, and 26696 left it on 21 December 2026 with the office-label write ([ADR 0029](adr/0029-office-label-naming-its-holder-credits-the-member.md)). 37959 left `data/held_fresh_parse.json` in the change of [ADR 0030](adr/0030-a-checked-list-of-turns-starts-a-turn-at-a-damaged-label.md), so 16 were on the list, and the wrong-credits write of 21 December 2026 rebuilt it. The parser fixes of 22 December 2026 take 6 of the 16 off the list and add 3 D1 holds, and the maintainers' ruling of the same day releases 38102 as parsed, so 12 are on it. The 7 wait on the write that rebuilds them; each of the others needs a parser fix, a ruling or accepted link drift. The plan, the stored rows of every rebuilt report and two full `pg_dump` backups from before the guarded re-parse of 13 October 2026 were kept outside the repo; they are temporary unless moved.
  2. The stored rows drop 0.19% of body text inside reports with rows (after write #3). Headings, time stamps, chair annotations, and question numbers still get no row (decision review, finding 7, open). The split between the remaining classes is not measured.
  3. Unbolded speaker labels and lists inherit the last speaker. An unbolded office label that names its holder is read in every older-system report since the office-label write of 21 December 2026 ([ADR 0029](adr/0029-office-label-naming-its-holder-credits-the-member.md)). Labels no rule can read are credited from a checked list since the wrong-credits write of 21 December 2026. ADR 0027 also leaves 2 rows in 26810 and 26932 alone, where an answer's label sits in the middle of a question row. Also open are lists inside a member's speech, 83 "Certificate of Urgency handed in." rows, 4 rows in two stale reports (26467, 27699) that the non-speech repair could not match, and 6 rows of a Budget statement in report 22691 resumed after a suspension, which have no speaker where they were credited to Mr Speaker. Annex tables after a heading are ministers' own tables in written answers and stay with them. [ADR 0030](adr/0030-a-checked-list-of-turns-starts-a-turn-at-a-damaged-label.md) lists 78 turns (224 rows in 44 reports) for credit: the 181 rows two readers read, 35 rows a second search found, and 8 rows in 37959 that the parser now reads without the list. The list is a floor, and a label damaged in another way may still be hidden.
  4. Glued and split words, markup residue, lost text, and wrong speakers remain in the speech fidelity loop ([speech-fidelity-loop.md](report/speech-fidelity-loop.md)). Open work includes paragraphs cut inside `<pre>` blocks, the 5 footnote-digit rows of report 23268, and review findings 6 to 13: the Tier C heading exemption, text dropped with no row, column numbers, vernacular marking, row identity, the 1,568-report rebuild sample, `footNote` and `mpNames`, and small points. The loop stops when Tier A's weighted upper bound by characters is 1% or less, Tier B's is 2% or less with both detectors below source typo rates, and every remaining class is listed with its corpus count here. Round 6 is a cap.
  5. The ADR 0001 rule that drops speaker strings starting with "_" also drops real names written with a leading underscore. Round 0 removed the stray `__` from 33 such labels, "__Dr Teo Ho Pin" among them. One name is left, `_S_ hawn Huang Wei Zhong (Jurong)` on 2 rows; the other 10 strings starting with "_" are italic headings.
  6. In report 24248 Gan Kim Yong's label merged into the heading, so the fallback start line once dropped his opening speech. The parser keeps it as 30 rows with no speaker and kind SPEECH (`052540d`), stored after write #3. The record prints no label for it, so the rows keep no label; `data/unlabelled_speech.json` credits them to Gan Kim Yong, and stage 8 stores the credit as a `speaker_id` once the write runs. The report is on the per-report Tier A list in [data-loss-register.md](data-loss-register.md).
  7. After write #3, for 465 stored rows in ten reports the speaker is known to be wrong. The right speaker is known for all of them except the 7 rows of 42017, a notice of motion that no member spoke, and it is not stored. The rows are unlinked. The ranges file now names the right member for nine of the ten reports, and stage 8 credits the rows without storing a label; 42017 stays out of the file.

### The three numbers

Three numbers measure how much of the record is linked to a member: the ADR 0001 rate, the all-rows rate, and text share. `scripts/attribution_text_share.py` prints all three for Parliaments 0 to 11. Parliament 0 is the Legislative Assembly, 1955 to 1965. Its three elected terms are in the `legislative_assembly` table. Quote all three together. Never quote the first on its own.

| Metric | What it counts | Stored after write #13 ([figures](figures/2026-11-02-write13.txt)) |
|---|---|---|
| ADR 0001 rate | Linked rows / rows with a speaker string, minus "hon. Member(s)" and strings starting with "(" or "_" ([ADR 0001](adr/0001-attribution-denominator.md)) | 515,789 / 521,752 = 98.86% |
| All-rows rate | Linked rows and credited rows / every speech row, NULL-speaker rows included. A credited row has no label and a `speaker_id` | 515,789 / 609,915 = 84.57% |
| Text share | Characters of body text in a linked or credited row / characters of body text in every report with markdown, including reports with no rows. The denominator leaves out the report header fields (`Title:`, `MPs Speaking:`); the script (`efa477d`) leaves the `(proc text)` tag out of the count | 181,081,186 / 186,124,265 = 97.29% |

A row with no label and a `speaker_id` counts as linked in the all-rows rate and the text share, and stays out of the ADR 0001 rate, which is about labels. The table has no credited rows: credits from `data/unlabelled_speech.json` await a write (458 rows in 9 reports, plus 30 rows of 24248). The script logs credits separately, with JSON fields `credited_row_count` and `credited_character_count` beside linked counts.

Write #13 gave the clerk's record of a paper handed in, such as "Certificate of Urgency handed in.", no speaker and kind PROCEDURAL (`51ef90d`; the "A record that a paper was handed in" row in the [data loss register](data-loss-register.md)). It changed the speaker of 122 rows in 116 reports, all in Parliaments 0 to 11. After write #13 the speech table holds 1,115,837 rows.

Text share measures objectives 2 and 4 together: the record retrievable by speaker. Setting a row's speaker to NULL removes it from the ADR 0001 denominator, so that rate rises when the parser gives up on a line. The other two denominators retain those rows.

Text share overstates too. The [second audit](report/north-star-audit-2026-10-13.md), counted on 13 October 2026, found it about 1.7 points high: its denominator is the markdown after the parser's own start line, so text html2text lost is invisible, and a report collapsed to one speaker counts its whole body as attributed. Its strict text share is 95.12%, and about 94.6% after hand-checked precision. None of the three numbers says whether a link is right.

Where the body text goes, Parliaments 0 to 11, stored after write #3: 97.35% in linked rows, 0.67% in rows with an unlinked speaker string, 0.05% in ADR-excluded rows, 1.63% in rows with no speaker, 0.11% in reports with no rows, and 0.19% dropped inside reports that have rows. Every step that changes or drops source text, with its cost, whether it can be undone and who decided it, is in [data-loss-register.md](data-loss-register.md).

Whole-table rows by kind after write #5 ([ADR 0009](adr/0009-speech-kind-column.md)). The counts separate speech with no speaker from non-speech rows. A row with a speaker is always SPEECH.

| Kind | Rows, stored after write #5 |
| --- | --- |
| SPEECH, speaker known | 950,014 |
| SPEECH, speaker NULL | 488 |
| PROCEDURAL | 50,381 |
| CHAMBER_EVENT | 5,838 |
| EDITORIAL_NOTE | 3,186 |
| DOCUMENT_TEXT | 5,388 |
| HEADING | 12,358 |
| UNCLASSIFIED | 20,784 |
| kind NULL (reports write #3 did not rebuild) | 2,275 |

### What "parsed" means in each check

Automated passes do not establish that text has the right speaker.

| Check | Passes when | Misses |
|---|---|---|
| `scripts/diagnose.py` | A title line is found | Zero or wrong speeches; it discards the `get_speeches` output |
| `scripts/run_sanity_check.py` | Title found, at least one speech, no NULL speaker, on a fixed sample | Wrong speaker or lost text; it rewards crediting procedural lines to the last speaker |
| `scripts/run_no_speech_validation.py`, `scripts/run_exclusion_sanity_check.py` | A zero-row report has no bold speaker markup | Speeches without bold labels |
| `scripts/trace_speaker_links.py` | Stored links equal what the resolver returns today | Whether the resolver is right; role-context rows are not re-evaluated |
| `scripts/check_link_plausibility.py` | It always passes; it lists linked rows whose person was absent or unlisted that sitting, unlinked speaker strings outside the known-unlinkable classes, and sittings with a short attendance list | Wrong links to someone who was present; it cannot tell a wrong link from a wrong attendance row. Counted on 14 October 2026, it flagged 378 (report, person) pairs, and a 30-pair sample was 24 attendance errors, 0 link errors |

The only correctness evidence is by hand. The first hand check after write #10 found 996 of 1,000 right (99.6%, Wilson 99.0% to 99.8%). The precision of linked rows to quote is the second hand check, drawn after write #11 ([hand-check-2-2026-11-02.md](report/hand-check-2-2026-11-02.md)): 999 of 1,000 credited rows right, Wilson 99.44% to 99.98%. The same check compared every sampled row's words with the stored source. No row had a word lost, added, or changed (one-sided 95% ceiling 0.30%), and 7 of 1,000 had an error of any kind, 6 of them a stray space beside italics (ceiling 1.31%). Taken with the first hand check as one sample, 1,995 of 2,000 rows are right (Wilson 99.42% to 99.89%) and 14 have an error of any kind (ceiling 1.09%). By rows, Tier A is 0.07% (bound 0.12%) for Parliaments 0 to 11 and 0.02% (bound 0.04%) for Parliaments 12 to 14 ([round 5](report/speech-fidelity-loop.md#round-5)), and 0.00% for Parliament 15, where 0 errors in 5,754 rows give a bound of about 0.10% at round 5's design effect ([round 6](report/speech-fidelity-loop.md#round-6-parliament-15-20-october)).

### Parliaments 12 to 15, beside the headline

The latest stored figures for Parliaments 12 to 14 are after write #8 ([figures](figures/2026-10-18-write8.txt)); Parliament 15 is after its backfill (counted on 19 October 2026, [figures](figures/2026-10-19-backfill-15.txt)). `scripts/attribution_text_share.py` uses the same filters as the headline.

| Scope | ADR 0001 rate | All-rows rate | Text share |
|---|---|---|---|
| Parliament 12, stored after write #8 | 82,994 / 83,600 = 99.28% | 82,994 / 87,272 = 95.10% | 29,291,515 / 29,681,714 = 98.69% |
| Parliament 13, stored after write #8 | 133,042 / 134,514 = 98.91% | 133,042 / 139,601 = 95.30% | 41,854,202 / 42,329,888 = 98.88% |
| Parliament 14, stored after write #8 | 207,422 / 208,869 = 99.31% | 207,422 / 215,116 = 96.42% | 59,434,269 / 60,053,202 = 98.97% |
| Parliament 15, stored after the backfill | 62,050 / 62,292 = 99.61% | 62,050 / 63,909 = 97.09% | 17,789,377 / 17,926,064 = 99.24% |

The newer-system load has 5 unlinked "Mdm Speaker" misprints for "Mdm Deputy Speaker" (counted on 14 October 2026). [ADR 0002](adr/0002-role-holder-attribution.md) defines the role-holder rules. Whole-table source-gap counts are under "Next work and other gaps".

Only 2 attendance rows remain unlinked: A.V. Winslow's, because he has no `Speaker` row (counted on 2 November 2026). A hand alias links the Andrew Fong row to Fong Sip Chee. The Parliament 15 backfill log counts 4,106 new attendance rows, all linked.

The load's decisions, run order, judgement calls, and evidence are in [post-2012-load.md](report/post-2012-load.md).

### Verdict against the done tests, whole corpus

The done tests cover every record up to 15 April 2025, the end of Parliament 14, and include the hansard app, because a researcher must be able to reach the record. Parliament 15 falls after that cutoff; test 4 covers it through the link check counted on 19 October 2026, and test 2 through round 6 counted on 20 October 2026. Before launch, write #8 re-parsed every report with text with the current parser, except the 126 it held, and write #9 released 60 of those 126. The done tests come from the [third independent audit](report/north-star-audit-2026-10-17.md), after write #7 and the 750 sitting-level Deputy Speaker links, and the maintainers agreed them. Tests 11 to 13 were added on 11 December 2026, after the site was scored against a definition of a finished website: it fulfils its purpose under routine upkeep, and what is left to build is expansion. They cover what tests 1 to 10 leave out.

| Test | Verdict |
|---|---|
| 1. Coverage: every SPRS hit to the cutoff stored, textless records named | Pass for every hit SPRS returns, after the coverage refill; 6 hits the search engine counts are never returned, so they cannot be fetched. A crawl of SPRS finds 41,839 hits. The 18 textless reports other than `atbp` are source failures, named in Appendix A of the [data loss register](data-loss-register.md). [Crawl evidence](report/north-star-audit-2026-10-17.md#o1-the-crawl); [remaining gaps](coverage-gaps.md). |
| 2. Speaker index: stopping rule holds, Parliaments 0 to 11 and 12 to 14 separately | Pass after write #9. One-sided 95% upper bounds by characters for Tier A and B are 0.095% and 0.984% in Parliaments 0 to 11, and 0.003% and 0.045% in Parliaments 12 to 14, below the 1% and 2% gates. The detectors read below source typo rates when they last ran, on 18 October 2026, before write #8 and write #9. Parliament 15 has both bounds at 0.000% and no pipeline detector hit. [Round 5](report/speech-fidelity-loop.md#round-5), [post-write re-read](report/speech-fidelity-loop.md#round-5-reads-that-write-9-made-stale), and [round 6](report/speech-fidelity-loop.md#round-6-parliament-15-20-october). |
| 3. Sitting metadata: attendance everywhere, every newer-format list filled | Pass. The older format provides no sections, annexures, vernaculars or a2b list, so those are not gaps. |
| 4. Linking: Wilson lower bound of 95% on a fresh hand check | Pass after write #11: 999 of 1,000 credited rows right (99.9%, Wilson 99.44% to 99.98%). The missed paper-handed-in record is fixed by `51ef90d`, which write #13 stored. Write #10's figures are in [`docs/figures/2026-11-02-write10.txt`](figures/2026-11-02-write10.txt), with an entry in [figures-history.md](report/figures-history.md). [Second hand check](report/hand-check-2-2026-11-02.md#result); [first hand check](report/hand-check-2026-11-02.md). |
| 5. Markdown: stopping rule holds, reports losing over 5% of tokens fixed or listed | Pass with round 5 (test 2). All 19 reports losing over 5% of tokens are listed with their loss in [Appendix B of the data loss register](data-loss-register.md#b-reports-that-lose-more-than-5-of-their-html-word-tokens-19). The parser defect in 22103 (97.7% loss from a stray `<` before a heading) is fixed by `fee2dc3`; write #8 stored its markdown and 32 speech rows. |
| 6. Tracking: per report type figures after every write, kept in the repo | Pass. `scripts/attribution_text_share.py` prints the three numbers, the zero-row count and the single-speaker collapse share per report type within each Parliament group, `CLAUDE.md` makes every write end with a run, and the output is kept in `docs/figures/`, starting with `2026-10-17-round8.txt`. |
| 7. Stored rows equal a fresh parse, or the exception is listed with its reason | Pass, with a listed residue: 12 held reports (19 after write #12, less 31718, 26696 and 37959, less the 6 the parser fixes of 22 December 2026 release and 38102, released by ruling the same day, plus the 3 D1 holds the fixes add) and 124 textless reports (114 with NULL content, 10 with an empty string). After write #9 every other report equalled the parser at `45b0a8a`. Write #11 and write #12 rebuilt the reports they released with the parser at `49617da`, and write #13 rebuilt 116 reports with the parser at `51ef90d` and released none. The pass does not say the held reports are fine: each still waits on a parser fix or a ruling. The [third audit](report/north-star-audit-2026-10-17.md#stored-rows-against-a-fresh-parse) made the first comparison; the exceptions and unexplained differences are below. |
| 8. Strategies section true of the code | Pass (`97ef7ff`, `2d7189f`). |
| 9. App served publicly over the whole corpus | Pass. The site and API run as one container, and on 23 October 2026 the home page and `/api/coverage` answered without a login. Every stored report served on 19 December 2026 (test 13); takedowns answer 410 by design. [App audit](report/north-star-audit-2026-10-17.md#app). |
| 10. Freshness: 14 unattended successful runs in a row, and one deliberate failure that alerts | Met. The reader's dates stay true only while the daily refresh keeps running, and this test measures that. The alert half passes: on 30 October 2026 a deliberate failure sent both the Telegram alert and the healthchecks.io failure ping. The run count, taken from `refresh_run` on production on 5 December 2026: 14 scheduled runs in a row succeeded from 23 October to 5 November. The runs of 13 November (a permission error) and 14 November (the minutes index answered with a challenge) failed, and every run since, 21 from 15 November to 5 December, succeeded. Each started within 61 seconds of 04:00 SGT (`0 20 * * *` UTC). [Refresh and alerts](refresh.md). |
| 11. Tasks: a reader can complete the five tasks in hansard `docs/user-testing.md` on the live site | Pass on simulated sessions only. No session with a person has run. 34 scripted sessions ran the five tasks on the live site on 6 and 7 December 2026. The 2 failed tasks kept after review were one researcher who wanted an export, which waits on Parliament's permission. |
| 12. Upkeep and cover: the maintainer's routine upkeep keeps the site's promises, and as far as possible someone else can keep them while the maintainer is away | Pass on upkeep, not met on cover. Upkeep is the daily refresh, the two home desktop timers, the monthly picture typing, the supervised Bill and Act link runs, the quarterly hand check, and the corrections log. The log is behind: its last row is 13 November 2026, and the Winslow links write of 5 December is not in it. On cover, a takedown works from a phone (hansard `docs/takedown.md`), but nobody other than the maintainer has the access to do one. |
| 13. Every report serves: each stored report answers 200 on the live site, or 410 for a takedown | Pass on 19 December 2026, with the 410 half not exercised. A run requested the page of every stored report on openhansard.sg, one a second, from 16:23 on 18 December to 08:44 on 19 December. 46,960 reports answered 200 in the run, the 133 without text among them. Five requests failed twice while the desktop running the check lost its network link, at 20:01 and 03:40, and each answered 200 when requested again the next morning. Every 200 page was larger than the 404 page, so none was the empty page a report address gets while the database cannot be reached, which answers 200 at the 404 page's size. On a sample of 89 reports, `/api/reports/<slug>`, which the page reads, answered 200 and matched the database. No report answered 410, so the takedown list names no stored report. A made-up slug answered 404 at the start and end of the run, and a well-formed slug with no report (`oral-answer-99999999`) answered 404 too. |

### Freshness check

Count the 14 latest `refresh_run` rows by `started_at`: all must be `SUCCEEDED` and start unattended on the 04:00 Singapore schedule (`0 20 * * *` UTC). For the alert half, break one run on purpose (a wrong `DATABASE_URL` on the refresh job is enough) and check that the Telegram alert and healthchecks.io `/fail` ping both arrive. [refresh.md](refresh.md) describes the alerts and exit-code ping.

### App behavior

Search uses a rum index, which cleared most of the search failure, and a second rum index on the sitting date of each speech row, which cleared the rest ([ADR 0010](adr/0010-speech-sitting-date-set-by-each-writer.md)). On production, relevance takes 0.12 to 6.28 s in every shape tested. With the API at hansard `b5608fb`, every date-order shape measured on production takes under 1 s: oldest first "government" 0.43 s and "housing" 0.22 s, newest first "government" 0.47 s, and a Parliament or one-year filter 0.05 to 0.10 s.

A member's party changes inside a Membership (one `Speaker` row per person per Parliament) are stored in `partyaffiliation` and shown as numbered notes beside the party: 41 Memberships and 113 dated spans, each with a source (hansard `0cfea3f`, `83c8946`, `bb46fb8`). The app change is in hansard (`bb46fb8`, adjusted by `fd26361`), and the methods page describes the notes as shipped. Their display on production is unchecked.

### The residue behind test 7

After write #12, 19 reports kept their stored rows. The following 16 remained on 21 December 2026: 31718 left the list on 11 December 2026, 26696 left it on 21 December 2026 with the office-label write, and 37959 left it the same day with the wrong-credits write (ADR 0030). A report leaves the list only through a write that rebuilds it, and joins only through a ruling recorded here. The parser fixes of 22 December 2026 take 6 off the list ahead of that write and add 3 D1 holds, and a ruling the same day releases 38102 as parsed. Until the write, those 7 and 46 other reports the fixes change keep stored rows that differ from a fresh parse.

| Reason | Reports | Count |
|---|---|---|
| A parser fix that is in the code and waits on the write that rebuilds the report. The fixes of 22 Dec 2026, each with a fixture: 23268, a closed footnote block ends at an italic heading; 31083, an italic heading after a kept line before the first label is a HEADING row (its rows are also in [data/unlabelled_speech.json](../data/unlabelled_speech.json)); 32676, a time on its own line after "at" joins its sentence; 38225, a bold fragment inside a paragraph joins the sentence; 40150, a quoted headline a member reads out is their words; 41944, an italic lead-in before a name that rose is part of the chamber event. 38102 is released as parsed by the maintainers' ruling of 22 Dec 2026, which keeps the header block of a written answer with no label (section line, date and title) as rows with no speaker, as for every report with no label. They are off `data/held_fresh_parse.json` but keep their stored rows until that write | 23268, 31083, 32676, 38102, 38225, 40150, 41944 | 7 |
| Held under rule D1 after the parser fixes of 22 Dec 2026: the parse is better, but old shared links into the report would open another member's words. 24685 has 7 such links (its italic heading is now kept); 20977, 21535 and 39386 have 1 each, from the HEADING row added before their first label | 20977, 21535, 24685, 39386 | 4 |
| Held on purpose: a person edited the rows by hand, and the rows stay held ("Held on purpose" in the [data loss register](data-loss-register.md)) | 22647, 22650 | 2 |
| Held under rule D1 at write #12: the parse is better, but old shared links into the report would open another member's words. 8732 has 4 such links, 31722 5, 18272 2, and the others 1 each. 8732 and 18272 are also in [data/unlabelled_speech.json](../data/unlabelled_speech.json) | 8732, 18272, 22063, 31722, 39945, 41149 | 6 |

Separately, a read of 3,497 reports with a row starting with `_` found 206 rows in 90 non-held reports that differ in another way, and 8 non-held reports whose parse has another row count. In 84 of the 90, the stored row credits a "Resolved, That ..." motion to its mover, often the Leader of the House, while the parse gives no speaker. In 5 reports, 118 rows have no stored speaker where the parse gives one. These differences remain unexplained and unchanged.

All of them differ from a fresh parse. The 10 D1 holds can follow if the maintainers accept link drift, because no tool preserves those links. [data/held_fresh_parse.json](../data/held_fresh_parse.json) lists the 12 still held with their reasons, and the `Apply` workflow reads it as the write's `--held` file. The held file of write #12, `plans/held-release/held_option_b.json`, listed the 19.

Report 26696 left the parser-fix row because its held reason no longer stands. The parse drops three bare language-note lines, but their content is kept as the `language_note` of the rows after them, and making the parser keep the lines would not hold the ordinals, because the new first row moves every row by one. The shared links survive the move: of its 136 stored rows, 128 land on the same paragraph, 1 on the same sentence now joined into one row, 7 on nothing, and none on another member's words. The office-label write rebuilt it.

Report 37959 left the parser-fix row because the listed turns of [ADR 0030](adr/0030-a-checked-list-of-turns-starts-a-turn-at-a-damaged-label.md) stop the parse from running Mr Govindaswamy's turn on over the two members after him. The wrong-credits write of 21 December 2026 rebuilt it.

Once test 10 passes, the scraper is in upkeep, with the standing aim to credit every word uttered in parliament to the person who said it, even procedural speeches. It runs the daily refresh, fixes errors readers report, and fixes every kind of serious (Tier A) error a hand check finds, however few rows it touches. Accuracy work has no end point. A hand check runs once a quarter, and after any write that changes more than 1% of credited rows (hansard `docs/adr/0009-ai-readers-person-judges-flags.md`).

### Where more work stops paying

Published peers report less than this project. The Knesset corpus reports 94.5% of speaker strings matched to its member database, and 98.3% speaker-name correctness on a hand-checked test set; a 2026 paper linking the UK Hansard corpus to MPs reports 89.3% for the Commons; ParlaMint, the Australian Hansard datasets, and TheyWorkForYou publish no linking rate. None found resolves an unnamed presiding officer to a person: ParlaMint tags the role, the Knesset corpus flags the chair, and Spain's ParlaMint corpus leaves them blank. So work on unnamed chairs, or resolver tuning that moves the rate by tenths of a point, is past the point of value. Work that moves text share, coverage, or measured precision is not. What peer projects do that this one does not is in [peer-projects.md](peer-projects.md).

The stopping rule requires a count for every remaining class. This census uses master `2b74a2b`, with three fixes included; rows mark later counts. The [round log](report/speech-fidelity-loop.md) holds the detail.

| Class | Rows | Reports | Countable characters | Harm |
|---|---|---|---|---|
| Italic title stored as a SPEECH row (60 of 60 read were headings) | 9,782 | 1,094 | 293,008 | Tier C |
| Of those, an italic title that closes a member's run and is credited to the previous member | 2,281 | 157 | 49,933 | Tier C |
| Bare time stamp credited to a speaker | 51 | 51 | 427 | Tier C |
| "#### [... in the Chair]" credited to a speaker | 0 | 0 | 0 | None left |
| `<pre>` table stored one row per line (about 15,500 of the rows are real tables) | 18,591 | 863 | 388,269 | Tier C |
| Prose cut across rows inside `<pre>`, a lower bound (542 cuts) | 1,021 | 162 | 37,103 | Tier B |
| Footnote digit glued to a word or number (`2f5cc5d`, `53eac45`); only 2 and 3 count as exponents, never after an apostrophe. Remaining stored rows counted on 26 October 2026 after `scripts/apply_footnote_markers.py` | 5 | 1 (23268) | not counted | Tier B |
| Labels that are not people: headings 52 rows in 7 reports, a table caption and cell in 22806 (8), a report title in 32642 (5), junk such as a bold "Question" or "To ask" (48) | 113 | 15 | 9,081 | Tier A where the text is a member's or the chair's (about 7,000 characters), otherwise Tier C |
| Member speech swallowed by a footnote run (23268, fixed in the parser on 22 December 2026, waits on the write) | 6 | 1 | 1,297 | Tier A |
| Caption text after a bold "Table N:" (23627, 43250), kept as HEADING rows with their text in both fresh parse and stored rows | 0 | 0 | 0 | None left |
| Caption-only bold lines, no row by design under WS3 | 42 lines | 28 | 475 words | Tier C |
| A column marker that leaves a `****` line, so a paragraph stays cut across it: 405 cuts, about 300 to 355 of them real (15 of 20 sampled); 684 rows, 259 reports and 678,438 characters without the 50 cuts after a link-title line; older system only; a lower bound | 770 | 293 | 694,905 | Tier B |
| Reports with markdown and no rows: 22 hold prose a person said or wrote (94,547 characters; 14 ministers' addenda to the President's Address with no label, 8 other addenda, 33574 alone 27,467), 16 hold procedural records or first readings (2,500), 664 are appendix stubs, assent lists, adjournment records, and order-read stubs | 0 | 702 | 220,800 (208,633 in Parliaments 0 to 11) | Lost text for the 22; the rest are stubs and records |
| Near-miss procedural lines left by fix 2: "The amendment(s) read(s) as follows:" with no marker (9), "Original Question put, and agreed to." (6), "Resolved." (5), "Bill accordingly read the Third time." (2), "+The following amendments stood ..." (2), five single rows. The parser gives the bare amendments note, "Original Question put, "That ..."", the plus-marked amendments note and "Bill accordingly committed" no speaker (`6560581`), and rules cover the other three, so the stored rows change at the next re-parse. A fresh parse still credits 15 lines in 13 reports: "Questions proposed." (31342), "Resolution, reported" (36434), "stood in the, name of" (33081), "Amendment(s) made:" (35601, 37255, 37912, 39657, 39659 twice), "Clause .2, as amended" (35601), "Clause 8 ... stand stand part" (37678), "Original Question, as amended, again proposed." (38530), "Main Question, as amended, (again) proposed." (41721, 41792) and "The following amendments stood on the Order" (29577). The 38 amendment lines listed after the 9 bare notes keep the member's speaker, because the note keeps the turn | 29 until a re-parse | up to 27 | 1,051 | Tier A, procedural line credited |
| First-reading leftovers: OCR-typo formulas (33648, 35994, 38770, 39997), 25885, 22343's split tail, trailing headings and time stamps in 6 reports, "theSenior" or "theSecond" glue in 13945, 13946 and 13953 | at least 12 | 15 | not counted | Tier A for 6 reports, Tier C for 6, Tier B for 3 |
| "The voting was as follows:-" (5 rows) and "Division Bells rung." (4 rows) credited to the chair. The parser gives the voting line no speaker (`4ab3497`), and a fresh parse already gives "Division Bells rung." none (37957), so the stored rows change at the next re-parse | 9 until a re-parse | not counted | not counted | Tier A until a re-parse |
| Footnote continuation lines (21601) | not counted | 1 | not counted | Tier A |
| A quoted motion after "Question proposed," credited to the previous member (40585, row 721650) | at least 1 | 1 | not counted | Tier A, scored by both round 5 readers |
| Double-marker notes (22949, 43048) and "(1)IATA" notes with no space (21163) | 4 | 3 | not counted | Tier A |
| Resumed Budget speech with no speaker in 22691, after the rebuild | not counted | 1 | 18,706 | Listed, not scored |
| Reports held after write #12, 6 under rule D1 | kind NULL on 2,275 | 16 | not counted | Stored rows from an older parser |
| Latent: a label title the parser did not know cut "Miss Penny Low (Pasir Ris-Punggol" at a bracket (24708). The parser counts Miss, Madam, Che, LG and COL as label titles (`31d727a`), and a fresh parse of 24708 keeps "Miss Penny Low (Pasir Ris-Punggol)" whole | 0 | 0 | 0 | None until a bold-only line with no colon appears. 6,828 "Miss" and "Madam" rows (2,461,263 characters) depend on the colon |
| Group labels ("An hon. Member" and 16 spellings) and real people whose label lacks an honorific the regexes know | 2,241 and 7,533 | 922 and 1,391 | 70,238 and 2,815,754 | Not errors; the ADR 0001 rate already excludes the "hon. Member(s)" forms |
| Markup residue: `**` in 50 rows and `__` in 247 rows (the write #4 replica, `hansard_replica`, recounted on 16 October 2026; the strip rule `1fc23a3` is written) | 50 and 247 | 22 and 164 | not counted | Tier C |
| Rows of kind UNCLASSIFIED, many of them PROCEDURAL, DOCUMENT_TEXT or HEADING in fact; readers flagged 199 of 9,043 round 3 and round 4 rows, and 59 of 8,773 round 5 rows (titles stored as DOCUMENT_TEXT, oath rolls and "Group N" captions as UNCLASSIFIED) | 20,944 | not counted | not counted | None; kind gates nothing |
| Text dropped inside reports that have rows: headings, time stamps, chair annotations, and question numbers | not counted | not counted | 0.19% of body text | Tier C (decision review, finding 7, open) |



## Strategies

### Raw first, derive second

Raw response tables store every external API response before transformation. Entity tables (`Report`, `Sitting`) keep every raw field; changed values are listed in [data-loss-register.md](data-loss-register.md): cleaned titles, sitting and session numbers filled from the header table, and empty strings stored as NULL. The source of truth is always recoverable. A stage skips rows that already exist, and dropping speech rows would lose their ids and links, so stored reports are rebuilt through planned, rehearsed writes.

### Staged, incremental population

`CLAUDE.md` lists the pipeline stages. `script.py` runs stages 5 to 9, the sitting, attendance, linking, and person stages. Stages 1 to 4 (search, report fetch, reports, and speeches) have no entry point there and run from the fill and rebuild tools. Each stage skips what is already stored, so a run resumes after an interruption. A rerun therefore never applies parser changes to stored rows.

### One request at a time, with backoff on 429

The gateway sends one request at a time, at least 2 seconds apart including retries, with a user agent naming the project. HTTP 429 triggers exponential backoff with jitter.

### Iterative parsing refinement

Parsing improvements follow a structured loop: inspect failure categories, apply a targeted fix, add a golden fixture, measure the attribution figures before and after, and commit to master. The speech fidelity loop ([speech-fidelity-loop.md](report/speech-fidelity-loop.md)) adds hand reads against the source and a stopping rule.

### Format-aware artifact removal

Raw HTML comes from two systems: sprs2 (sittings before 10 September 2012) and sprs3 (from that date). `utils/markdown_parser.py` and `services/speech.py` branch on `report_version` (the source-system version) where the two differ. Most cleaning steps, such as turning `&nbsp;` into a space and merging bold lines split across page breaks, run on every report. A step that applies to one system only is guarded by `report_version`, so the other system's output does not change.

### Principled attribution hierarchy

Bold speaker labels come first. For a report with none, attribution follows three fallback steps in `services/speech.py`:

1. If the `MPs Speaking` header lists exactly one name, the body goes to that speaker as one row.
2. Otherwise the report type decides: the speaker line of an `atbp` (Assent to Bills Passed) report, the minister of a President's Address addendum (or the President when no ministry heading appears), the mover of an adjournment motion, and the presenter of a bill or, in the newer system, a bill introduction.
3. If neither applies, the report stays unattributed. Multi-speaker appendix documents and authorless procedural orders get no invented speaker.

Nobody speaks an `atbp` notice of assent, but the Speaker writes and signs it, so its words are his, and it stands in for an announcement he would otherwise make in the House. The credit stays even when an accuracy sample counts it as an error.

### Diagnostic tooling as a first-class concern

Nothing exports statistics automatically. `scripts/attribution_text_share.py` prints the attribution figures by Parliament group and by report type when it is run, with the zero-row reports and single-speaker collapses, and `--output` keeps a copy in a file. `CLAUDE.md` asks for it before and after every parsing or linking change. The diagnostic scripts audit one failure category at a time without rerunning the full pipeline.

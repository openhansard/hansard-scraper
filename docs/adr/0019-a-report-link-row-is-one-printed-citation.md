# 0019. A report link row is one printed citation

Status: accepted, 9 November 2026. The shape of the table was settled at the two planning gates of the links build, by an independent reviewer while the maintainers were away. The number stays NNNN until the features that are built together land and the ADRs are numbered in order. The rule that a link comes only from a fixed rule that finds one target is hansard ADR 0011. Amended 21 December 2026: a row may hold the words that hand over to its target, with no full citation, when a hand-kept list names the pair (see the Amendment at the end).

Context. A report prints references to other reports. A correction says which statement it corrects, an answer says which report it replies to, and a debate resumed on a later day says which sitting it carries on from. The project turns these references into links between reports. A reader of the table sees a source report, a target report and a type, and cannot tell from those columns why the same two reports can appear in two rows. `plans/` is not committed, so nothing else in the repository says why.

Decision. A `report_link` row is one printed citation, stored on the report that prints it. It holds the link type, the rule that found the one target, the citation as the record prints it, and the two report ids. The table is unique on source report, target report and link type. When a correction pair is printed from both sides, each report cites the other, so the pair is two rows, one for each printing. The API returns such a pair once and builds the two-way display itself, with the relations `corrects`, `corrected_by`, `refers_to` and `continues`. A rule links only when it finds exactly one target. Zero or several targets give no link, and the plan records the reason.

Why. The project stores what the record prints (ADR 0013). A mirror row for the side that prints nothing would hold a citation nobody printed, and the row could not say which report carries the words. One row per pair would drop the direction of the printing. Some correction pairs are printed only on the corrected side, so a table that stored corrections from the correcting side alone would lose them. Keeping the printing in the row also lets a reader check any link against the report text, and lets the daily run tell a stale row from a current one by comparing the rule and the citation.

Consequences.

- A count of rows is a count of printings. A count of linked pairs is a query in the API, not a count of this table.
- The daily run inserts rows and never deletes, because the refresh role has no DELETE grant. A row that no longer matches the record is reported as stale, and `python -m scripts.apply_report_links --commit` rewrites the table.
- A write that adds, rewrites or deletes speech rows of any report ends with that script, since a citation lives in a speech row.

Alternatives.

- Store each pair once, with the correcting report as the source. This loses the pairs printed only on the corrected side and hides which report prints the citation.
- Store each pair twice, once for each direction, whether or not both sides print it. This adds rows the record does not print.

## Amendment, 21 December 2026

Context. Some answers hand over to a ministerial statement in words that cite no title, date or column. Questions 50321 and 50346, for example, say "in their Ministerial Statements on the Impact of the Middle East Situation on Singapore at the Parliamentary Sitting on 7 April 2026". No fixed rule finds one target from such words. The maintainers ruled on 21 December 2026 that a link may rest on an AI model having read both reports, if a second AI model checks each pair and every pair is on a list that cites its reports. The ruling covers this list and `data/hand_kept_lapsed_bills.json` only, and no person read the pairs one by one.

Decision. A `report_link` row may hold the words that hand over to the target instead of a full citation. Such a row has the rule `HAND_KEPT_PAIR` and the link type `REPLY`, and its `printed_citation` is a substring of one speech row of the source. `data/hand_kept_report_pairs.json` lists each pair with the reason that settles the target. The loader (`get_hand_kept_pair_links` in `services/report_link.py`) refuses a pair whose report is not stored, whose source is not an answer, that repeats an earlier pair, or whose words the source does not print. A pair that a fixed rule also links keeps the rule's row. The rest of this record stands: a row is one printing, stored on the report that prints it, and an entry names exactly one target.

Why. A reader of both reports can say which statement an answer points at when no rule can. The list keeps that reading, the substring check proves the words are printed, and the rule name lets anyone count and audit these rows apart from the rows a fixed rule found.

Consequences.

- A count of `report_link` rows by rule says how many rest on a reading and not on a rule. Rows of this rule are not a measure of what the rules find.
- The daily run and `python -m scripts.apply_report_links --commit` both make these rows from the same plan, so a rebuild and a refresh keep them. A stale row is reported as for any other rule.
- A change to the stored text of a source report that removes the words stops the plan with `HansardHandKeptEntryError` until the entry is fixed.

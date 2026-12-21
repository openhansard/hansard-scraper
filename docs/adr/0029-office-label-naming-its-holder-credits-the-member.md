# 0029. An office label that names its holder credits that member in every older-system report

Status: accepted, 21 December 2026. This change builds the parser rule, its fixtures and the docs. The supervised write to production ran the same day (Apply run 50761389382). It extends [ADR 0027](0027-plain-label-credits-the-named-member.md), which left this shape for a later change.

Context. In the older system a speaker label is usually bold. In 8 reports the record prints a minister's label in plain type with his name in brackets ("The Chief Minister (Tun Lim Yew Hock): Mr Speaker, Sir, I beg to move,"), and the parser read the line as a continuation. Report 39925 stored five rows of the Chief Minister's speech under the Minister for Communications and Works, and 26597 stored four of the Minister without Portfolio's under Mr Speaker. Reports 34980, 39981 and 39990 open with such a label and no member holds the floor, so their rows had no speaker, or took "Hon. Members" from a bold fragment inside the Chief Minister's sentence. The other three are 31714, 40003 and 42609. In all, 58 rows in 8 reports credit the wrong member or none.

[ADR 0027](0027-plain-label-credits-the-named-member.md) read plain labels in older-system `oral-answer`, `written-answer` and `written-answer-na` reports only, and only while a turn was open. It listed the same shape in other reports under "Not in this change", with 365 rows in 46 reports that mix real dialogue with lists of cut notices.

Decision. `services/speech.py::_get_inline_name_label_match` reads a plain line as a label in every older-system report type under two rules.

1. An office that names its holder ("The Chief Minister (Tun Lim Yew Hock):", "The Minister without Portfolio (Mr Lim Boon Heng):") is read in every report, and it may open one. No turn needs to be open.
2. A bare name ("Mr Tan:") is read as ADR 0027 reads it: in an older-system question report, while a turn is open. Elsewhere it is often a line quoted inside a speech.

The line that starts a turn also clears the preamble flag, so the rows after a label that opens a report are speech and not preamble. Every other guard of ADR 0027 stays: the text after the colon does not open "To ask", the label has 12 words or fewer outside its brackets, and it does not name the member who holds the turn.

Why office labels and not bare names. A rule that reads bare names in every older-system report changed 356 rows in 43 reports, and 127 of the 357 rows it read were wrong (36%). The wrong rows are quotations the parser cannot tell from dialogue: in 38691 Dr Lee Siew Choh reads out an exchange from the Hansard ("Dr Toh Chin Chye: Even to the Chairman."), and 38382 prints quoted dialogue with no quotation marks. They are also cut notices: a Committee of Supply list in 36395 prints each mover's name alone over his amendment. No guard separates them. The rule for office labels read all 58 rows and found none wrong.

Members do quote office labels. Lee Choon Eng quotes "The Minister for Labour and Welfare (Mr Lim Yew Hock): Mr Speaker, ..." in 40113 row 18, David Marshall quotes "The Secretary of State for the Colonies (Mr Alan Lennox-Boyd): ..." in 41294 row 33 and "The Parliamentary Secretary to the Minister for Home Affairs (Mr Chan Chee Seng) ..." in 38774 row 281. The rule skips all three because each quoted line opens with a quotation mark and `_INLINE_NAME_LABEL_RE` matches only at the start of the line. A quotation printed without the mark would be read as a label and would take the rest of the speech. No such line exists among the 58 rows, and the older system gains no report (it ends on 13 August 2012, the daily refresh adds newer-system reports only, and the recheck job never rewrites a stored older report), so the rule is safe on the stored corpus. The safety rests on the opening mark, not on the shape of an office label. Fixture `quoted_office_label_inside_a_speech_is_no_label` (40113) keeps it in view.

The label stays in the row's text. The parser already strips 290 plain office labels of the same shape in reports that are not questions (`_PLAIN_ROLE_LABEL_RE`), so a reader may ask why these 8 reports keep theirs. Three reasons.

- [ADR 0013](0013-store-what-the-record-prints.md) and [ADR 0027](0027-plain-label-credits-the-named-member.md) keep the printed label in the row for the same shape, and fixture 39958 encodes it.
- Stripping changes the opening words of 9 rows, and a shared paragraph link carries the row's first 8 words, so 9 shared links would stop landing on their paragraph. Keeping the label changes the opening words of 2 rows, the two where "Hon. Members" returns to the start of the text (34980 row 7 and 39981 row 4). Both links land nowhere, none lands on another member's words, and rule D1 passes.
- A kept label can be stripped later by a rule and a rerun. A dead shared link cannot be mended.

The cost is that a reader sees the member's name above the row and again as its first words, as in the 14 rows of ADR 0027. To undo the choice, strip the label in the rule and rerun the 8 reports.

Alternatives.

- Strip the label, as for the 290. It matches them and kills 9 links, as above.
- Read bare names in every older-system report, with or without a guard for cut notices. The guard fires 28 times in the corpus and never on an office label, so the office rule does not need it. No guard stops the quoted dialogue, which defeated a guard that skips a label after an unclosed opening quotation mark: it blocked 40 of the 127 wrong rows and left 87 in 4 reports.
- Check the label against the sitting's attendance list. The parser has no database, and the check flags 3 of 15 wrong runs and 7 right ones for misprinted names. It suits a read-only check of the output, not a guard.

Not in this change. About 185 rows stay under the wrong member.

| Shape | Reports | Rows |
|---|---|---|
| A chair with a bracketed name ("Mr Deputy Speaker (Mr Mammen): Order.") | 38912 | 1 |
| An office with no name ("The Prime Minister : You cannot stop me.") | 38500 | 4 |
| A bare name in the newer system | 11082 (5 Oct 2020), 16477 (12 Apr 2016) | 3 and 2 |
| An office label in the middle of a question row, which ADR 0027 leaves alone | 26810, 26932 | 2 |
| A bare name in an older report that is not a question | 29 reports | 175 |

The 175 rows are counted by each report's own verdicts and were not read again here. No rule separates them from quotations. The older system is closed and every row has been read once, so a checked list of turns could credit them without touching the 127 rows a bare-name rule gets wrong. It is a separate piece of work, after this write.

Consequences. 58 rows in 8 reports change speaker (34980, 39925, 39981, 39990, 40003, 26597, 31714, 42609). 2 rows change text, 34980 row 7 and 39981 row 4, where "Hon. Members" returns to the start of the row. No row is added or deleted and no ordinal moves in the 8. 18 rows change kind: 16 go from unclassified to speech, and in 42609 one unclassified row and one document-text row become editorial notes; `apply_fresh_parse` keeps the stored kind of a row whose speaker and text do not change, so those last two kinds are not written. Report 26696 joins the write. This rule does not change it: the parser already credits 29 of its rows to Sidek bin Saniff and 18 to Zainul Abidin Rasheed, which the older parser that wrote the stored rows did not, and the parse that was held for it joins its tail and moves its ordinals. The shared links survive the move, because a link carries the first 8 words as well as the ordinal and the site looks for those words near the old place: of 136 stored rows, 128 land on the same paragraph, 1 on the same sentence now joined into one row, 7 on nothing, and none on another member's words. 26696 leaves the held list with this write. The stored rows change only through a supervised re-parse. The write follows the order in `CLAUDE.md` and the register row.

# 0024. Count a repeated question once

Status: accepted, 10 December 2026. The maintainers ruled that a question a member asks twice counts once, in the report where it was answered, and that the rule is the exact one with a hand-kept list.

Context. A question can be printed in two reports. The minister defers it and the member asks it again on a later day, a written copy is printed beside the oral answer, an addendum adds further information, or a question that ran out of time is taken in a ministerial statement. Each report credits the member in `report_asker`, so a count of reports asked counts the one question twice. Person 69 reads 82 asked reports for 80 questions.

Decision. The credit that does not count gets a `report_asker_repeat` row. A row names the credit (`report_asker_id`) and the report where the question counts (`kept_report_id`). Nothing is deleted: both credits, both reports and every speech row stay stored, and a reader who wants the old count ignores the new table. A credit gets one row for each kept report, so a credit whose questions are kept in three reports has three rows (report 35382 has three kept reports). The table is unique on the credit and the kept report. It records a `rule` (`SAME_TEXT`, `CITATION` or `HAND_KEPT`) and a `kind` (`DEFERRED`, `WRITTEN_COPY`, `CONTINUED`, `FURTHER_INFORMATION` or `TAKEN_IN_STATEMENT`).

The rule, in order:

1. Candidates are two different reports with a credit for the same person.
2. A credit's question text is its opening row ("To ask", "asked", or an inline "asked the") plus the sub-part rows after it, "(a)", "(b)" and so on. A question that stood in the member's name takes the "To ask" row after the stood line that names the member. A surname matches as a whole word, so "wing" in "following" does not credit a member named Wing with every stood question (report 38568). A text of fewer than 90 cleaned characters is not matched, because a short text such as "To ask about housing" is too common.
3. Two texts are the same when they are equal after a fixed clean-up: lower case, punctuation removed, curly quotes straightened, "the", "a" and "an" removed, a leading question number removed, and everything before "to ask", "asked" or "ask" removed. The loose rule that the first analysis used (a similarity score) is not used, because it joined two pairs of different questions that the exact rule and the guard keep apart (reports 15855 and 15856, and 21157 and 21164).
4. The two sittings are 30 days apart or fewer.
5. Pairs form groups by union-find, so three reports of one question are one group.
6. The guard blocks a pair when both questions are answered, neither report is a cross-reference, and the titles differ once a leading "ADDENDUM" is dropped. A cross-reference is a report that says "please refer to", "has been addressed in", "addressed in the oral" or "refer to my reply". The guard stops two answered questions on different subjects from joining when a member uses the same words twice. Reports 15855 and 15856, and 21157 and 21164, are misprints of this kind and do not join.
7. The keeper of a group is the report with the highest rank on these tests, in order: the title does not start with "ADDENDUM"; an answer follows the question; the member's question was put (source `ASKED_LINE`) when the group has an answer; the latest sitting; the highest report id. A group with no answer keeps its latest report. Report 40245 beats 40301, 46357 beats 46417 and 41781 beats 41815 by these tests.
8. A credit is marked only when every question the member has in that report is a repeat kept in another report. A credit with one repeat and one new question is not marked. No stored credit is in that position today, and `tests/test_report_asker_repeat_rule.py` holds the case.

A question is answered when 30 or more words follow it from a speaker who is not the asker or the chair, or when a row prints "supplied the following answer" or "supplied the following information". The asker's own rows and the chair's rows count only after such a line. A deferral phrase ("deferred", "postponed", "another day", "written reply", "stand over" and similar) in a short row of 40 words or fewer, or in a chair row, means no answer. A holding reply in the first answer row ("will be tabled", "take some time", "will be supplied as soon as") means no answer; report 40301 holds one at 44 words. A report stored as not asked aloud has no answer unless it prints a supplied line.

The citation rule. A report that cites the date of an earlier answer links to it: "pursuant to his reply ... on 18th November, 1964" or "stood on the Order Paper of 29th January, 1962". The date comes from the first three rows and must be earlier than the sitting. The printed year in report 40360 is "l958", so the pattern reads a leading "l" as the digit one. The target is the member's report on the cited date. When the member has several that day, the one whose title key equals the citing report's is the target, and when none matches, the only report that day is. Both credits must hold exactly one question. Otherwise there is no link. The pair of person 499 (reports 38831 and 38891) fails this, because the citing title is misspelt and he has two reports that day, so it is on the hand-kept list.

The hand-kept list, `data/question_repeats.json`, holds 9 pairs: persons 26, 35, 42, 116 (two pairs), 267, 408, 499 and 500. Each entry names the person, two reports by SPRS id with the question's position in each, a reason, and a source. A hand-kept pair is exempt from the window and the guard. `populate/report_asker_repeats.py` raises when a full run finds an entry that matches no stored question, so a re-keyed or removed report cannot silently drop a pair.

Kinds, by the first test that holds: `TAKEN_IN_STATEMENT` when no report in the group holds an answer; `FURTHER_INFORMATION` when either report is an addendum; `WRITTEN_COPY` when the sittings are the same day and exactly one report is a written answer; `CONTINUED` when both questions are answered; otherwise `DEFERRED`.

Choices the plan left open, and what this build does:

- When a credit has edges from more than one rule, the most hand-made rule names the row: `HAND_KEPT` over `CITATION` over `SAME_TEXT`.
- The refresh run (step 12b of `docs/refresh.md`) inserts only, because the write role has no DELETE or UPDATE grant. It reads the new reports and the same members' reports within 30 days and on cited dates. It inserts a mark when the credit has no stored mark, the credit or the kept report is new, and the kept credit is not itself marked. A new report that becomes the keeper of a stored group leaves a chain, with the older mark pointing at a report that is itself marked: the count is right. Every other mark it counts in its log line and leaves for a supervised run of `scripts/apply_report_asker_repeats.py`, which deletes and rewrites the table.
- A rerun of `apply_report_askers.py` deletes the repeat rows that name the credits or reports it rewrites, because of the foreign key, and rebuilds the whole table in the same transaction. `remove_excluded_reports.py` deletes the rows that name a removed credit or a removed kept report and checks the count against its plan. It leaves the table without those marks until `apply_report_asker_repeats.py` runs, and says so in its log.
- The cited-date pattern reads years from 1000 to 2999. It finds no extra citation on the stored data.
- Report 47403 is a second SPRS id for report 21212 with the same file name, text and 58 speech rows, and goes on `data/excluded_report_ids.json`, keeping 21212. The two report rows hold different subtitle fields, "(Lessons learnt)" in the kept row and "(Findings and measures to prevent recurrence)" in the removed one, so the removal drops the second field. The kept report's text prints it as a body heading, and the raw hit keeps it. The removal should run before the first full fill, because the keeper rank would keep 47403 over 21212 on the id tie-break. If it runs after, it deletes the rows kept in 47403 and 21212 counts again, which is right.
- The alias that links the asker of report 41741 sits in `utils/speaker_resolution.py`. It ships with this build but is not part of the rule.

Consequences.

- A count of marked credits counts the questions a member asked twice, not the questions asked. Reports and credits stay as the record prints them.
- The table does not change the answered list. A member's answered questions still list a repeat in each report that holds an answer, and `/api/ministries/{id}/questions` still lists a repeat twice. Each needs its own pass.
- On the local copy of production the rule marks 103 credits of 76 members in 105 rows, with at most 5 credits for one member. Four of the 103 belong to the duplicate pair 21212 and 47403 and drop out when the removal runs. Person 69 loses reports 35338 and 35382, so the count goes from 82 to 80.

Alternatives.

- The loose rule (a similarity score over the question text) was rejected. It joins parallel questions that differ in a few words.
- Deleting the dropped credit was rejected, because the record prints the credit and a delete would lose it.
- A group with no answer could keep its earliest report. The maintainers chose the latest.

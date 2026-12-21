# 0030. A checked list of turns starts a turn at a line whose label the record prints damaged

Status: proposed, 21 December 2026. The parser change and the list are built and rehearsed. Nothing has been written to production. Royce has not ruled on the list or on the 17 extra turns below.

Context. [ADR 0029](0029-office-label-naming-its-holder-credits-the-member.md) left about 185 rows under the wrong member and said a checked list of turns could credit them without the 127 wrong rows a bare-name rule reads. Two readers then read the rows. A review of their list fixed it at 78 turns, 224 rows and 44 reports: the readers' 57 turns (181 rows), 17 turns (35 rows) the readers were not shown, and 4 turns (8 rows, all in 37959) that a plain re-parse already credits.

In each of those turns the record prints a label in plain type, damaged or oddly shaped: "Mr Jeyaretnam. Mr Deputy Speaker, Sir," in 31609, "Tan Lim Yew Hock:" in 34181, "Dr Goh Keng Sweet On a point of order" in 39356, a semicolon in place of the colon in 28918, a bare name in the newer system in 11082, and a label followed by a language note in 20416. [ADR 0027](0027-plain-label-credits-the-named-member.md) and ADR 0029 read only the shapes they name. The parser leaves a line of any other shape under the speaker before it, or under nobody when no turn is open. In 31609 the whole of Mr Jeyaretnam's speech against an adoption Bill is stored under the minister who moved the Bill.

Decision. `data/listed_turns.json` lists the lines that open a turn under such a label. Each entry holds:

- `report_id`: the SPRS report id, which is the report's `report_id` and not its row id.
- `first_words`: the first 60 characters of the line, which are unique in the report. They must open with the printed label and carry words past it.
- `printed_label`: the label as the record prints it.
- `credited_speaker_name`: optional. It names the member when the printed label is too damaged to resolve.
- `reason`: one sentence on what is wrong with the line.

`schemas/listed_turn.py` validates the file and `utils/data_files.py::get_report_id_to_listed_turns` loads it, beside the loaders for `data/unlabelled_speech.json`. The two files stay apart: that one lists speech with no printed label, and this one lists speech whose label is printed and damaged.

`services/speech.py::_parse_speeches` takes the report's listed turns. On a plain-type line that starts with an entry's `first_words`, it starts a turn whose speaker is `printed_label`, as it does for an ADR 0027 label, and it clears the preamble flag. The turn ends where any other turn ends. The entry names no closing line, so no run can end late. The label stays in the row's text, as [ADR 0029](0029-office-label-naming-its-holder-credits-the-member.md) keeps it.

- `credited_speaker_name`. Stage 8 resolves the name with `resolve_speech_speaker_id`, the ordinary resolver, and credits the member to the listed row and to each following row of the turn that has the printed label and no `speaker_id`. An entry with no name leaves the link to the ordinary pass, which finds the member from the printed label. Only 9 entries carry a name (reports 25810, 26199, 28496, 28871, 30254, 34181, 34245, 39288, 39356). A name the resolver cannot find raises and stops the stage. The review first proposed an exact lookup by name and Parliament. It would have raised on four entries, because Lee Kuan Yew, Chan Chee Seng, Yaacob Bin Mohamed and Goh Keng Swee have no row for the Legislative Assembly and the ordinary resolver falls back to the 1st Parliament.
- A listed line that is gone. When no line starts with `first_words`, or two do, and the line is not printed in bold, the parse raises `HansardListedTurnError` and stops that report. This covers a report Parliament revises: the supervised revision write parses the new text with the list applied and stops when a line has changed.
- A line printed in bold. When the source now prints the label in bold, the line opens a turn on its own and the entry counts as done. Stage 8 finds no stored row it can credit and skips it.
- Every caller that parses a report passes the list: the daily load, the refresh runs, `apply_fresh_parse`, `apply_report_revisions` and the other scripts that call `get_parsed_speeches`.
- 37959 leaves `data/held_fresh_parse.json`. The held reason was that the parser ran Mr Govindaswamy's turn on over the two members after him. With those turns listed it does not.

The list is a floor. It holds the turns that a search for one label shape found, a second search for other shapes added, and a person read. A label damaged in another way could still be hiding, and its rows would stay under the wrong member. The absence of a turn from the list is no proof that its speaker is right. The older system is closed, so the list does not go stale, and a later search adds entries and nothing else changes.

Why a list and not a rule. ADR 0029 counted the cost of a rule for bare names: it read 357 rows and 127 were wrong, because the parser cannot tell a quoted exchange from dialogue. The list reads only turns a person has read. Fixtures hold the two cases a rule would get wrong: a quoted exchange inside a speech (38735) and a quoted Hansard inside a question (39410).

Why only the opening line. The first design listed an opening line and a closing line for each run. With only the opening line there is no closing line to choose, so no run can end late, and the parser finds the end the way it does for every other turn. The rows that result match the reviewed list one for one (see the build report).

Not in this change. Four rows the review ruled as stored stay as stored: 38735 row 199, 39410 rows 377 and 379, and 39138 row 164. Each sits inside a quotation or a footnote. A test checks that the data file lists none of the three reports. 31714 row 44 was credited by the ADR 0029 write.

The 17 extra turns. The review added 17 turns, 35 rows in 16 entries, for label shapes the readers were not shown (one entry, 38691 row 820, covers two turns, because row 823 follows from it): a semicolon, a full stop or no colon after the label (28918, 28999, 30389, 31609, 31009, 38966, 40377), a damaged name (34181, 39356), a collective label such as "An Hon. Member" (29045, 41191, 42509) and a label with no turn open (20417, 37959 rows 49 to 50, 38691 rows 820 and 823, 39021). They are the last 16 entries of the file and the last commit of this change. Reverting that commit leaves them out and changes nothing else.

Consequences. I read the plan for the 44 reports through the read-only login on production on 21 December 2026, one keyed report at a time. It holds 10,437 stored rows and 10,437 parsed rows, with 224 updates: 224 change speaker, 4 change text and language note (37959 rows 58, 64, 67 and 97, where the label leaves the text), none moves an ordinal, and there are no deletes, inserts or markdown changes. The 224 rows are the rows of the reviewed list, row for row. 16 of them also change kind, from unclassified to speech.

A rehearsal on the 3 December local copy, inside a transaction that was rolled back, gave the same plan except for 39040, where the copy is older than production. After the write the stored rows equal the list. Stage 8 links 220 of the 224 rows to the member the list names, 56 of them through `credited_speaker_name`, and leaves 4 ("An Hon. Member" and similar) with no link. A second dry run plans 0 reports, and the undo returns the digests of the rows. Of the 10,437 shared links, 10,210 land on the same words and speaker, 220 on the same words under another speaker, 4 on nothing (the 37959 rows above) and none on another member's words.

Four reports (34181, 38691, 39288, 41804) differ from the parse afterwards in the kind of one row each. `apply_fresh_parse` keeps the stored kind of a row whose speaker and text do not change, so they stay as stored.

If Royce rules out the 17 extra turns, the write is 30 reports and 189 rows, and 14 reports drop out. Reverting the last commit does that.

To undo the choice, remove the entries and rerun the 44 reports, or restore the rows saved before the write.

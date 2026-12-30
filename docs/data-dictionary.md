# Data dictionary

This dictionary describes the tables, columns, sources, and limits of the parliamentary records published by SPRS, from the colonial Legislative Assembly through the present Parliament, including the proceedings before independence, when Singapore was a British colony and then part of Malaysia.

Each record is one parliamentary item, such as a question, debate topic, bill reading, or ministerial statement, identified by parliament number, sitting date, and report ID. The parser extracts individual speeches and attributes them to named speakers.

For HTML artifacts and parsing edge cases, see [parsing.md](parsing.md).

---

## Data model

The model links sittings to attendance, sitting dates to minutes, reports to speech rows and divisions, and people to their per-parliament rows.

```
Sitting (one day's session)
  └── Attendance  (one row per person listed in PRESENT/ABSENT)

Sitting date
  └── Minutes     (the Votes and Proceedings file of that date)
        ├── MinutesDivision (one division the file prints)
        └── MinutesRecordedDissent (one list of Members dissenting or abstaining)

Report (one parliamentary item within a sitting)
  ├── Speech      (one utterance by one speaker)
  ├── Division    (one recorded vote)
  │     ├── DivisionVote       (one printed name and the side it stood on)
  │     └── DivisionPartyCount (members per party and side)
  └── RecordedDissent (one list of Members who had a dissent or abstention recorded, no division)
        └── RecordedDissentMember (one printed name)

Person (one row per individual)
  └── Speaker    (one row per person per parliament)
```

`Sitting` also has `AttachedFile` rows, one per file it lists. `Report` has `AttachedFilePointer` rows, one per download link in its raw HTML, and a pointer can name its `AttachedFile`. `AttachedFileAddressCheck` holds what SPRS answered for each address, joined to both by `download_value`. `Report` also has `ReportPicture` rows, one per inline picture in its raw HTML. `ReportAskerRepeat` marks the `ReportAsker` credits whose question another report holds.

`Report` and `Sitting` share `sitting_date`, `parliament_number`, and `volume_number` as natural join keys. `Speech.speaker_id` links to `Speaker.id` where the match has been resolved.

The sitting API returns five nested lists: permissions to be absent (PTBA), debate sections, annexures, vernacular files, and the Assent to Bills Passed list (`a2bList`, the Bills assented to and their assent dates). `Sitting` keeps them as serialised JSON in `ptba_list`, `sections`, `annexures`, `vernaculars`, and `a2b` for record purposes. The raw `hansardsittingdateresponse` table holds `sections`, `annexures`, `vernaculars`, and `a2b` too, with the same content. Only the annexure and vernacular lists are also stored row by row, in `AttachedFile`.

---

## Tables

The tables below describe parliamentary items, sittings, people, party affiliations, bills, Acts, supplements and listings, parliamentary questions, offices and ministries, report links, attached files, leave, seats, recorded votes, and the Budget, then the four report search views. Every table also has an integer primary key `id`, which the field tables leave out. The four views have no `id` column.

### Report

One row per parliamentary item, the smallest unit of parliamentary business: a single oral question, bill reading, or ministerial statement. A sitting holds multiple reports. This entity table extends `HansardWebsiteResponse`, the raw API response table with one row per Hansard entry, and has a one-to-many relationship to `Speech`.

| Field | Type | Meaning |
|---|---|---|
| `parliament_number` | int | Parliament session number. 0 = the Legislative Assembly (1955 to 1965). |
| `volume_number` | int | Hansard volume number. Volumes span multiple sessions. |
| `sitting_number` | int | Sitting number within the session. From the search hit, or, where the hit has none (older system, 2003 to 2011), from the `Sitting No` line of the report's header table. |
| `sitting_date` | datetime | Date of the sitting. |
| `speech_number` | int | Item sequence number within the sitting (the `sno` field from the API). The 1,691 rows added on 13 October 2026 (refetch) store `sno` as the position within their monthly search window, not the global position, so `sno` is not comparable across those rows and the earlier ones. |
| `report_id` | str | The SPRS identifier for this report. Unique in `Report`; the raw `HansardWebsiteResponse` table keeps every search hit, so it can hold the same id twice. |
| `report_type` | str | Category of parliamentary business. See [Report types](#report-types) below. |
| `title` | str | Cleaned title. Mojibake corrected; HTML entity artifacts and tags stripped; trimmed; a title repeated around commas keeps one copy. |
| `title_tsv` | tsvector | The title as a Postgres search vector, generated and stored by the database: `to_tsvector('english', title)` after a space is put after each slash between letters or digits whose run of letters, digits and slashes holds a letter, so "BOARD/BUILDING" gives the two words "board" and "build" in their printed order (migration `7d44c2295c51`). A run with no letter, such as "1/2" or "12/2020", stays one word. A generalized inverted index (GIN) serves title search. |
| `original_title` | str | Title as the API returned it, or the title Parliament lists now for a report in `data/report_title_corrections.json`. |
| `subtitle` | str | Parenthetical subtitle if present, e.g. `(in Malay)` or `(Continued)`. |
| `markdown_content` | str | HTML content converted to clean markdown. `NULL` if the API returned no HTML. |
| `content` | str | Raw HTML from the API, stored as received except that a NUL byte becomes U+FFFD (`services/hansard_website.py`). For the older system (sittings before 10 September 2012, `report_version` sprs2) it is the API's `htmlContent`; for the newer system (sprs3) it is `resultHTML.content`. Newer-system `atbp` records have no text and keep it `NULL`; see [ADR 0003](adr/0003-newer-system-raw-mapping.md). A report that `scripts/apply_report_revisions.py` wrote holds the text of its latest `CHANGED` check in `report_recheck` instead, and the raw row keeps the first fetch ([ADR 0026](adr/0026-supervised-writes-follow-parliaments-revisions.md)). |
| `report_version` | str | `sprs2` for the older SPRS system, `sprs3` for the newer one. The parser branches on it. |
| `html_file_name` | str | The search hit's `htmlFileName`, SPRS's file name for the report's HTML. NULL where the hit has none. For an older-system report it is the id the topic request sends (`services/hansard_website.py`: `get_topic_id`), with `report_id` as the fallback. |
| `column_start` | int | Start of the printed column range of an older-system report, set by `scripts/apply_column_numbers.py`. |
| `column_end` | int | End of that printed column range, set by `scripts/apply_column_numbers.py`. |
| `printed_place` | int | Where the report prints in Parliament's own copy of its sitting, set by `scripts/apply_printed_places.py` and, for a new report, by the daily refresh. From 10 September 2012 it is the position of the report's section in `sitting.sections`, counting from 1. Before that it is the word offset in the sitting's `html_full_content` of the first 12-word run of the report's text found there once and in no other report of that sitting. 0 is an assent report with no text, which prints before every section. `NULL` when no rule places the report. Compare it only within one sitting. `speech_number` is kept as the API gives it. |
| `printed_place_rule` | enum | The rule that set `printed_place`: `SECTION_TEXT`, `SECTION_TITLE`, `SECTION_TITLE_AND_SUBTITLE`, `FULL_TEXT_RUN`, `ASSENT_FIRST`, or `NOT_PLACED`. `NULL` on a report the script or the refresh has not reached. |

### Speech

One row per utterance within a report. The parser extracts speeches from `markdown_content` by detecting bold speaker names (`**Name:**`).

| Field | Type | Meaning |
|---|---|---|
| `ordinal` | int | Position within the report, starting from 0. |
| `speaker` | str | Speaker name as it appears in the transcript, with title prefix stripped. `NULL` if attribution failed. A row after a supplied-answer line in an older-system oral or written answer has the answerer's label as the report's "MPs Speaking" header prints it, or the printed office when the header lists none, and the line has no speaker (see [ADR 0025](adr/0025-supplied-answers-credit-the-answerer.md)). A row that opens with a label printed in plain type in an older-system question report has that label as its speaker, and the label stays in the transcript (see [ADR 0027](adr/0027-plain-label-credits-the-named-member.md)). So does a row that opens with an office label that names its holder, in any older-system report (see [ADR 0029](adr/0029-office-label-naming-its-holder-credits-the-member.md)). |
| `transcript` | str | Text of the speech in markdown. |
| `transcript_tsv` | tsvector | The transcript as a Postgres search vector, generated and stored by the database: `to_tsvector('english', transcript)` after a space is put after each slash between letters or digits whose run holds a letter, as for `report.title_tsv` (migration `bc992503025f`). A GIN index and two indexes of the Postgres `rum` extension serve word search. Migration `12a74b358dfc` dropped `ix_speech_transcript_fts` and `ix_report_title_fts`, the GIN indexes over `to_tsvector('english', transcript)` and over `title`, which nothing read. |
| `sitting_date` | datetime | The report's `sitting_date`, set by the writer that builds the row (see [ADR 0010](adr/0010-speech-sitting-date-set-by-each-writer.md)). Never `NULL`. This lets a rum index return word matches in date order, and lets the index for relevance order filter by the year of the date (see the amendment in [ADR 0014](adr/0014-speech-report-type-set-by-each-writer.md)). |
| `report_type` | str | The report's `report_type`, set by the writer that builds the row (see [ADR 0014](adr/0014-speech-report-type-set-by-each-writer.md)). Never `NULL`. This lets both rum indexes filter word matches by type. |
| `report_id` | int | FK → `Report.id`. |
| `speaker_id` | int | FK → `Speaker.id`. `NULL` where the match has not been resolved. Populated in stage 8. |
| `kind` | SpeechKind | `SpeechKind`, Postgres type `speechkind`: `SPEECH`, `PROCEDURAL`, `CHAMBER_EVENT`, `EDITORIAL_NOTE`, `DOCUMENT_TEXT`, `HEADING`, or `UNCLASSIFIED`, saying what the row's text is. See [ADR 0009](adr/0009-speech-kind-column.md). |
| `column_start` | int | Printed column the row starts in, kept as printed even when it is a likely misprint. |
| `column_note` | ColumnNote | `ColumnNote`, Postgres type `columnnote`. With `column_suggested`, carries the reading of the printed column: a likely misprint and the column the marker sequence suggests, a speaker named in the column before, or a marker printed with the letter l for the digit 1. |
| `column_suggested` | int | The column the marker sequence suggests for a likely misprint; see `column_note`. |
| `language_note` | str | The language note the record prints at the start of the row, such as "(In Mandarin):" after the speaker's name: the words inside the brackets as printed ("In Mandarin", "in Malay", the misspelt "In Mandarain"), without emphasis marks. The parser takes it out of `speaker` and `transcript` and keeps it here. A note printed on a line of its own is kept on the speaker's next row. `NULL` where the row has no note. See the language note row of `docs/data-loss-register.md`. |

### ReportAsker

One row per asker of a parliamentary question in a report.

| Field | Type | Meaning |
|---|---|---|
| `ordinal` | int | Order of first appearance. Unique with `report_id`. |
| `printed_name` | str | Name as the record prints it. |
| `source` | ReportAskerSource | `ReportAskerSource`, Postgres type `reportaskersource`, saying which rule found the name. |
| `reader_printed_name` | str | Member who read out a question that stood in an absent member's name, otherwise NULL. |
| `report_id` | int | FK → `Report.id`. |
| `speaker_id` | int | FK → `Speaker.id`, NULL when the printed name resolves to no single Membership. |
| `reader_speaker_id` | int | FK → `Speaker.id`, for the reader. |

### ReportAskerRepeat

One row for each credit that does not count and each report where its question counts. A credit whose questions are kept in three reports has three rows. Unique on `report_asker_id` and `kept_report_id`. Neither the credit nor the report is deleted, so a reader who wants every credit ignores this table. See [ADR 0024](adr/0024-count-a-repeated-question-once.md).

| Field | Type | Meaning |
|---|---|---|
| `rule` | RepeatRule | `RepeatRule`, Postgres type `repeatrule`: `SAME_TEXT` (the same question text within 30 days), `CITATION` (a report cites the date of the earlier answer), or `HAND_KEPT` (a pair in `data/question_repeats.json`). |
| `kind` | RepeatKind | `RepeatKind`, Postgres type `repeatkind`: `DEFERRED`, `WRITTEN_COPY`, `CONTINUED`, `FURTHER_INFORMATION`, or `TAKEN_IN_STATEMENT`. |
| `report_asker_id` | int | FK → `ReportAsker.id`, the credit that does not count. |
| `kept_report_id` | int | FK → `Report.id`, the report where the question counts. Indexed. |

### ReportParticipant

One row per person and role in a parliamentary question report, so a member who holds two roles has two rows.

| Field | Type | Meaning |
|---|---|---|
| `ordinal` | int | Unique with `report_id`. |
| `role` | ParticipantRole | `ParticipantRole`, Postgres type `participantrole`. |
| `role_source` | ParticipantRoleSource | `ParticipantRoleSource`, Postgres type `participantrolesource`, saying which rule found the role. |
| `first_ordinal` | int | The `speech.ordinal` of the person's first row in that role. |
| `printed_name` | str | Name as the record prints it. |
| `answering_for_printed` | str | The "for the" or "on behalf of the" bracket as printed, otherwise NULL. |
| `office_printed` | str | Office as its source prints it. |
| `office_class` | OfficeClass | `OfficeClass`, Postgres type `officeclass`. |
| `office_source` | OfficeSource | `OfficeSource`, Postgres type `officesource`, saying which source gave the office. |
| `report_id` | int | FK → `Report.id`. |
| `speaker_id` | int | FK → `Speaker.id`, NULL when the printed name resolves to no single Membership. |

### ReportQuestionState

One row per report and state that the record prints for a parliamentary question, unique on `report_id` and `state`.

| Field | Type | Meaning |
|---|---|---|
| `state` | QuestionState | `QuestionState`, Postgres type `questionstate`. |
| `printed_text` | str | Line or title that shows the state. |
| `first_ordinal` | int | The `speech.ordinal` of the row that prints it, NULL when the title does. |
| `report_id` | int | FK → `Report.id`. |

### ReportPutTo

One row per office a parliamentary question report says the question was put to.

| Field | Type | Meaning |
|---|---|---|
| `ordinal` | int | Unique with `sprs_report_id`. |
| `office_printed` | str | Printed office, indexed. |
| `printed_text` | str | Phrase as printed. |
| `source` | ReportPutToSource | `ReportPutToSource`, Postgres type `reportputtosource`: `ASKED_THE`, `TO_ASK_THE`, or `MISPRINTED_OPENING`. |
| `first_ordinal` | int | The `speech.ordinal` of the row that prints it. |
| `sprs_report_id` | str | FK → `Report.report_id`. |

### ReportLink

One row per printed citation of another report, stored on the report that prints it. A citation is a note that names the other report, or its date and the column of the printed volume (`report.column_start` to `report.column_end`). Unique on source, target, and link type, with a check that source and target differ. A pair printed from both sides is two rows, and the API returns it once. See [ADR 0019](adr/0019-a-report-link-row-is-one-printed-citation.md).

| Field | Type | Meaning |
|---|---|---|
| `link_type` | ReportLinkType | `ReportLinkType`, Postgres type `reportlinktype`: `CORRECTION`, `REPLY`, or `CONTINUATION`. `REPLY` means the source refers to the target: an answer's Please refer note, or a citation by date and column in a report of any type. |
| `rule` | ReportLinkRule | `ReportLinkRule`, Postgres type `reportlinkrule`: the rule that found the one target, `PRINTED_TITLE_ON_PRINTED_DATE`, `SAME_TITLE_ON_PRINTED_DATE`, `LAST_PART_ON_PRINTED_DATE`, `TITLE_KEY_ON_PRINTED_DATE`, `HAND_KEPT_TITLE_ON_PRINTED_DATE`, `PERSONAL_EXPLANATION_TITLE_ON_PRINTED_DATE` (a correction to or from a personal explanation, found by its exact printed title), `ANNUAL_BUDGET_STATEMENT_ON_PRINTED_DATE` (a Budget debate heading to the Annual Budget Statement of its printed date), `PRINTED_COLUMN_ON_PRINTED_DATE` (a cited column and the date printed in the same citation), or `PRINTED_COLUMN_ON_PARAGRAPH_DATE` (a cited column, and the one date printed earlier in the same paragraph), or `HAND_KEPT_PAIR` (a question that hands over to a ministerial statement in words that cite no title, date or column, listed in `data/hand_kept_report_pairs.json`). The two column rules match on the date and never on the printed volume number, because the numbers printed from 1955 to 1959 differ from `report.volume_number`. |
| `printed_citation` | str | Citation as the record prints it. For a `HAND_KEPT_PAIR` row, the words of the source's text that hand over to the target, which cite no title, date or column. |
| `source_report_id` | str | FK → `Report.report_id`, the report printing the citation. |
| `target_report_id` | str | FK → `Report.report_id`, the cited report. |

### ReportPicture

One row per inline picture in `report.content`: an `<img>` tag whose `src` is a base64 `data:` URI. The parser drops these tags before it builds the markdown, so a table printed as a picture reaches no speech row. Each row keeps the picture's bytes and, for a table, a division list or a block of text, a typed copy. The typed copy is our reading of the picture, never the record's text (ADR 0013). Two independent transcriptions and a judge that checked every cell against the picture made it. `scripts/apply_report_pictures.py` loads the rows from a plan file and reads the bytes from `report.content` itself.

| Field | Type | Meaning |
|---|---|---|
| `kind` | PictureKind | `PictureKind`, Postgres type `picturekind`: `TABLE`, `DIVISION_LIST` (the names of a division's Ayes, Noes and Abstentions), `TEXT` (a block of notes or quoted prose printed as a picture), or `OTHER` (a chart, photo, map or diagram). |
| `picture_index` | int | The picture's place among the report's inline pictures, counted from 0 in the order of `report.content`. Unique with `report_id`. |
| `content_offset` | int | Character offset of the `<img` tag in `report.content`. |
| `follows_ordinal` | int | The `speech.ordinal` of the row the picture follows, found by matching the report text before and after the picture to the stored rows. 0 when the picture comes before the first row. `NULL` when neither side matched. |
| `media_type` | str | The data URI's media type in lower case, `image/png` or `image/jpeg`. |
| `size_bytes` | int | Length of the decoded picture. |
| `sha256` | str | SHA-256 of the decoded picture, indexed. A picture printed in two reports has two rows with the same value. |
| `picture_bytes` | bytes | The decoded picture. |
| `typed_copy` | JSONB | Our reading of the picture: `heading`, `tables` (each with `caption`, `header_rows`, `body_rows` and `notes`, every cell a string), `uncertain` (cells the judge could not read with confidence) and `note`. Text is copied as printed. A merged cell repeats in every position it covers, a superscript is written after `^`, and a division list is one single-column table per printed group of names, its label as the caption. A `TEXT` copy is one table with an empty caption and no header rows, its body one single-column row per printed paragraph or note, in printed order. `NULL` for `OTHER`. |
| `report_id` | int | FK → `Report.id`, indexed. |

### Sitting

One row per sitting date, covering a full day of proceedings and multiple reports. Fields are `NULL` where the older or newer API format omits them; see [parsing.md](parsing.md). This entity table extends `HansardSittingDateResponse`, the raw API response table with one row per sitting date, handling both old and new API formats with all fields `Optional`. It adds `markdown_content`, parsed from `html_full_content`. Its four JSON TEXT columns (`sections`, `annexures`, `vernaculars`, and `a2b`) are copied from the raw row, where they are null for an older-format sitting.

| Field | Type | Meaning |
|---|---|---|
| `parlement_no` | int | Parliament number. Intentional typo from the API (`parlimentNO`). |
| `session_no` | int | Session number within the parliament. For an older-format sitting, read from the header table of its HTML, because the response leaves it out. |
| `volume_no` | int | Hansard volume number. |
| `sitting_no` | int | Sitting number within the session. Read from the header table of the HTML where the older-format response leaves it out. |
| `sitting_date` | str | Date string as returned by the API. |
| `online_pdf_file_name` | str | Filename of the online PDF for this sitting. |
| `html_full_content` | str | Raw HTML of the full sitting proceedings, with any NUL byte removed by the gateway. `NULL` from 10 September 2012: the newer system serves none. |
| `ptba_from` | str | PTBA date range start (old format). |
| `ptba_to` | str | PTBA date range end (old format). |
| `part_session_str` | str | Part/session label string (new format only). |
| `start_time_str` | str | Start time of the sitting (new format only). |
| `speaker` | str | Speaker of the House for that sitting (new format only). |
| `attendance_preview_text` | str | Preview text for the attendance section (new format only). |
| `ptba_preview_text` | str | Preview text for the PTBA section (new format only). |
| `atb_preview_text` | str | Preview text for the ATB section (new format only). |
| `date_to_display` | str | Display-formatted date string (new format only). |
| `pdf_notes` | str | PDF notes (new format only). |
| `wa_text` | str | Written answers text (new format only). |
| `location_text` | str | Location of the sitting, e.g. `"in contemporaneous communication"` (new format only). |
| `att_start_pg_no` | int | Attendance start page number (new format only). |
| `ptba_start_pg_no` | int | PTBA start page number (new format only). |
| `atbp_start_pg_no` | int | ATBP start page number (new format only). |
| `member_id` | str | Member ID (old format only). |
| `report_type` | str | Report type string (old format only). |
| `portfolio` | str | Portfolio (old format only). |
| `member_name` | str | Member name (old format only). |
| `report_version` | str | Report version (old format only). |
| `report_start_col` | str | Report start column (old format only). |
| `report_end_col` | str | Report end column (old format only). |
| `title` | str | Title (old format only). |
| `column_start` | str | Column start (old format only). |
| `report_content` | str | Report content (old format only). |
| `column_end` | str | Column end (old format only). |
| `report_id` | str | Report ID (old format only). |
| `score` | str | Search score (old format only). |
| `max_result` | str | Max result (old format only). |
| `sno` | str | Sequential number (old format only). |
| `full_content_flag` | str | Full content flag (old format only). |
| `from_month` | str | From month (old format only). |
| `from_day` | str | From day (old format only). |
| `from_year` | str | From year (old format only). |
| `html_content` | str | HTML content fragment (old format only). |
| `subtitle` | str | Subtitle (old format only). |
| `content` | str | Content (old format only). |
| `speaker_names` | str | MP names string (old format only), from the API's `mpNames`. |
| `html_file_name` | str | HTML filename (old format only). |
| `ver_pdf` | str | Verified PDF flag (old format only). |
| `foot_notes` | str | Footnotes (old format only). |
| `foot_note_question` | str | Footnote question (old format only). |
| `foot_note_questions` | str | Footnote questions (old format only). |
| `foot_note` | str (JSON) | Footnote list, serialised (old format only). |
| `atbp_list` | str (JSON) | The older format's Assent to Bills Passed list, serialised (old format only). It is `[]` on every older-format sitting, counted on 8 December 2026; the older system prints its assents in the `atbp` report's text instead. |
| `ptba_list` | str (JSON) | Permissions to be absent, serialised from `ptbaList` in the API response. |
| `attendance_list` | str (JSON) | Attendance list, serialised from `attendanceList` in the API response. The source of `Attendance` rows from 10 September 2012. |
| `pdf_nodes` | str | PDF nodes (old format only). |
| `clarification_text` | str | Clarification text (old format only). |
| `clarification_title` | str | Clarification title (old format only). |
| `clarification_sub_title` | str | Clarification subtitle (old format only). |
| `question_count` | str | Question count (old format only). |
| `markdown_content` | str | Full sitting HTML converted to markdown. Used to parse attendance before 10 September 2012; `NULL` after. |
| `sections` | str (JSON) | Debate sections from `takesSectionVOList`, serialised. New format only. |
| `annexures` | str (JSON) | Annexure file references from `annexureList`, serialised. New format only. |
| `vernaculars` | str (JSON) | Vernacular speech files from `vernacularList`, serialised. New format only. |
| `a2b` | str (JSON) | The Assent to Bills Passed list from `a2bList`, serialised. New format only. Each item holds a Bill title as printed (`bill`, with its list numeral, such as " i. Good Samaritan Food Donation Bill") and an assent date as printed (`date`, such as "26 August 2024", null on an item that shares the date above it), plus `atbpPreviewText`. It is the bill list of the sitting's newer-system `atbp` report, whose `content` is null (scraper ADR 0003). On 8 December 2026, 114 sittings from 10 September 2012 to 3 November 2026 held 501 items. Every item numbered "i." carries a date (153 of 153) and every other item has none (348 of 348), and the dates of a list ascend. `apply_bill_assents.py` reads each item as an assent line of the sitting's textless `atbp` report: a blank date takes the date of the line above it, and `atbpPreviewText` is not read. A footnote asterisk after a title (six Supply Bill lines) stays in `printed_title` and is left out of the title key. |

### Attendance

One row per person per sitting, parsed from the PRESENT/ABSENT sections of `Sitting.markdown_content` before 10 September 2012 and from the structured `Sitting.attendance_list` from that date. Stage 7 parses the attendance rows.

| Field | Type | Meaning |
|---|---|---|
| `sitting_id` | int | FK → `Sitting.id`. Unique with `speaker_id`, so a linked member has at most one row per sitting. Rows with no `speaker_id` are not limited. |
| `speaker_name` | str | The registry name where the attendance name resolves to a `Speaker` row at build time, otherwise the name as listed after title stripping. In sittings up to 13 August 2012 a misspelt name that no other rule links resolves to the member it nearly names, counted in slips as `DivisionVote` counts them, against the roster of the Parliament. It stays as listed when another entry of the sitting already links to that member, or when two entries would take the same member. No column says which rule resolved a name. A list line that names no member (a heading, a table row, procedural text, a wrapped office title) gets no row, and a member listed twice in a sitting has one row, the present one. |
| `is_present` | bool | `True` = present, `False` = absent. |
| `location_name` | str | The constituency in parentheses after the name, in every era, spelled as the Elections Department spells it: `data/constituency_names.json` replaces typos and variant spellings, and seat types printed in place of a constituency ("Nominated Member", "ex-officio") and any other bracket text stay as printed. A "GRC" suffix is dropped, since the Elections Department leaves it out of the division's name. The newer API's `locationName`, which marks where a member sat during a hybrid sitting, stays inside `Sitting.attendance_list`. |
| `speaker_id` | int | FK → `Speaker.id`. `NULL` where the match has not been resolved. Set in stage 8. |

### AttendanceOffice

One row per attendance entry that prints an office, built from the entry line by stage 7's reader. An entry finds its attendance row by the speaker name it resolves to: the row's stored `speaker_name`, or, for a row linked after stage 7 wrote it, the roster name of its `speaker_id` (`populate/attendance_offices.py`).

| Field | Type | Meaning |
|---|---|---|
| `office_printed` | str | Office as the line prints it, trimmed of commas, periods, and spaces at its ends. |
| `entry_line_printed` | str | Whole entry line. |
| `office_class` | OfficeClass | `OfficeClass`, Postgres type `officeclass`. |
| `source` | AttendanceOfficeSource | `AttendanceOfficeSource`, Postgres type `attendanceofficesource`: `AFTER_CONSTITUENCY_BRACKET`, `AFTER_NAME_COMMA`, `CHAIR_FORM`, or `BEFORE_EX_OFFICIO_BRACKET`. |
| `extracted_at` | datetime | When the office was extracted. |
| `attendance_id` | int | Unique, an FK → `Attendance.id`. |

### OfficePrintedRange

One row per unbroken run of sittings at which one `Speaker` row's attendance entry printed the same office.

| Field | Type | Meaning |
|---|---|---|
| `office_printed` | str | Printed office. |
| `office_class` | OfficeClass | `OfficeClass`, Postgres type `officeclass`. |
| `sitting_count` | int | Number of sittings in the run. |
| `first_sitting_date` | datetime | First printed date, never an appointment or resignation date. See `docs/office-dates.md`. |
| `last_sitting_date` | datetime | Last printed date, never an appointment or resignation date. See `docs/office-dates.md`. |
| `built_at` | datetime | When the range was built. |
| `speaker_id` | int | FK → `Speaker.id`. |
| `first_attendance_office_id` | int | Unique, an FK → `AttendanceOffice.id`. |
| `last_attendance_office_id` | int | FK → `AttendanceOffice.id`. |

### Ministry

One row per name of `data/ministry_names.json`. The API exposes `ministry.id`, so a rerun keeps the id of a kept name.

| Field | Type | Meaning |
|---|---|---|
| `name` | str | Unique ministry name. |

### OfficeTitleMinistry

One row per printed office title and ministry it names, unique on `office_printed` and `ministry_id`. A row claims no ministry of that name existed.

| Field | Type | Meaning |
|---|---|---|
| `office_printed` | str | Printed title, indexed. |
| `ordinal` | int | Order within the title. |
| `source` | OfficeTitleMinistrySource | `OfficeTitleMinistrySource`, Postgres type `officetitleministrysource`: `CLOSED_LIST_RULE` or `HAND_KEPT_TITLE`. |
| `ministry_id` | int | FK → `Ministry.id`. |

### MinistrySeeAlso

One row per sourced link between two ministries, unique on the pair.

| Field | Type | Meaning |
|---|---|---|
| `note` | str | The source's words, quoted. |
| `source_url` | str | Source address. |
| `source_title` | str | The source's title, as "Agency, page title". |
| `effective_date_printed` | str | The date the source gives, as ISO at its own precision: `1959`, `2004-09`, `2012-11-01`. |
| `kind` | MinistrySeeAlsoKind | `RENAMED` or `FORMED_FROM`. Postgres type `ministryseealsokind`. |
| `ministry_id` | int | FK → `Ministry.id`. |
| `see_also_ministry_id` | int | FK → `Ministry.id`. |

### Speaker

Everyone who appears in the Hansard record. Identities scraped from parliament.gov.sg, plus the colonial Legislative Assembly list (`data/colonial_la_members.json`), the heads of state (`data/heads_of_state.json`) and the members the scrape omits (`data/unscraped_members.json`). One row per person per parliament. `person_id` groups the same person's rows across parliaments. The name "Speaker" is used because the table includes colonial Legislative Assembly members who were not Members of Parliament (MPs), and Governors, the Yang di-Pertuan Negara, and Presidents, who are not members at all. Rows are keyed by name, party, parliament number, and whether they are a Legislative Assembly member.

| Field | Type | Meaning |
|---|---|---|
| `name` | str | Name without title prefix. |
| `party` | str | Political party, one value per Membership (one person in one Parliament). It is the party on the ballot at the last election, general or by-election, that seated the member in it. On the 1955 to 1965 Assembly rows, Speakers and nominated members hold `Non-partisan` and ex-officio officials hold `Colonial Government`. A Speaker from outside the House holds `Non-partisan` in every Parliament (A.P. Rajah in Parliament 1, P. Coomaraswamy in Parliaments 1 and 2); scraped nominated members keep the source value (`Nominated Member of Parliament` on 125 rows). The apostrophe is always straight. parliament.gov.sg gives one party per person, so `data/speaker_overrides.json` (`party_overrides`) and `data/colonial_la_members.json` correct it per row. The switch history of a hand-typed row is in the `comments` field of `data/colonial_la_members.json`; the apply script does not write `speaker.comments`. |
| `parliament_number` | int | Parliament they served in. Parliament 0 is the Legislative Assembly (1955 to 1965): a member who sat only in the Assembly, and the Governors before 1959, have a Parliament 0 row. A member who sat in both the Assembly and Parliament 1 has one row, in Parliament 1. |
| `is_legislative_assembly` | bool | `True` on a row that holds a Legislative Assembly membership (1955 to 1965). parliament.gov.sg flags a person, not a row, so `data/speaker_overrides.json` corrects it per row. |
| `comments` | str | Footnote annotations from the source page, e.g. appointment dates or name changes. |
| `is_member` | bool | `False` for heads of state, who speak in the House (the Address) but are not members. |
| `person_id` | int | FK → `Person.id`. Set for every row by `populate_persons`. |

### LegislativeAssembly

The three elected terms of the Legislative Assembly (1955 to 1965), three fixed rows written by the migration that creates the table. This table has no `id`: the primary key is `election_year`. Parliament numbers its terms only from the renamed body, so every Assembly sitting is filed under Parliament 0 and `Report`, `Sitting` and `Speaker` keep that number as printed. The Assembly is split at the Elections Department's polling days (2 April 1955, 30 May 1959 and 21 September 1963). The site derives each person's memberships in a term by date from this table. No row links to it. The session number restarting at 1 on each term's first sitting corroborates the split, but it is not the rule, because it restarts on 8 December 1965 too, with no election.

| Field | Type | Meaning |
|---|---|---|
| `election_year` | int | Primary key: 1955, 1959 or 1963. |
| `polling_day` | date | The general election's polling day, as the Elections Department's past elections page lists it. |
| `first_sitting_date` | date | The term's first sitting in the record. |
| `last_sitting_date` | date | The last sitting the record files under the Assembly for the term. Reports from 8 December 1965 carry Parliament 1. |
| `constitutional_order` | str | The instrument the term sat under, as its formal title is printed. |
| `polling_day_source_url` | str | The page `polling_day` comes from. |
| `opening_masthead` | str | What the report prints at the term's first sitting. The 1963 term prints it on 22 October and 28 November 1963 only, then "FIRST SESSION OF THE LEGISLATIVE ASSEMBLY". |

### PartyAffiliation

One row per party a Membership sat for. The `Speaker` row keeps the ballot party, and this table adds the history. A check constraint requires exactly one source: `source_url` or `source_report_id`.

| Field | Type | Meaning |
|---|---|---|
| `party` | str | The party the Member sat for from `started_on`. |
| `started_on` | date | Date the party affiliation began. |
| `started_on_precision` | DatePrecision | `DatePrecision`, Postgres type `dateprecision`: `DAY` or `MONTH`. A `MONTH` date is stored as the first of the month. |
| `is_started_on_upper_bound` | bool | True when `started_on` is the earliest day a source shows the new party, rather than the day of the change. |
| `event` | str | One plain sentence for the footnote. |
| `source_url` | str | Source page outside the corpus. |
| `source_report_id` | int | FK → `Report.id`, for a Hansard report in the corpus. |
| `speaker_id` | int | FK → `Speaker.id`. |

### Person

One row per individual, grouping the per-parliament `Speaker` rows. Derived and rebuildable: rows join on identical names, then on names equal after title and inversion normalisation, subject to the hand decisions in `data/person_decisions.json` (`merge`, `distinct`, and `name` entries with a cited source). A person holds at most one speaker row per parliament. A merge across stored persons deletes the losing row and records its id in `PersonRedirect`.

| Field | Type | Meaning |
|---|---|---|
| `canonical_name` | str | Display name in "Given Surname" order. Stage 9 takes the most common spelling among the person's speaker rows, inverts a comma form ("Rajaratnam, S" becomes "S Rajaratnam"), and drops honorifics and the decorations BPM and BBM. A `merge` or `name` decision gives the name instead. `speaker.name` keeps the source form. A rerun of stage 9 renames existing persons. |
| `basis` | str | Which rule formed the group: `auto:exact`, `auto:normalised`, `review:merge`, or `single`. Stage 9 recomputes it on every run. |
| `notes` | str | Free text; unused so far. |

### PersonNameSpelling

One row per person and spelling in a spelling note, loaded by stage 9 from `data/person_name_spellings.json`. The table holds what the file holds. See [ADR 0017](adr/0017-elected-members-take-the-elections-departments-spelling.md). The site reads this table. The name resolver reads the file, not the table: every spelling except an `OTHER_NAME` links to the member like a roster name, in each Parliament the person sat in. Before stage 9 sets `person_id`, as in a rebuild from an empty database, the member's rows are those with the same roster name.

| Field | Type | Meaning |
|---|---|---|
| `ordinal` | int | Order within the person. Unique with `person_id`. |
| `spelling` | str | The spelling as its source prints it. Unique with `person_id`. |
| `kind` | PersonNameSpellingKind | `CANONICAL` for the row that equals `person.canonical_name`, `OTHER_SPELLING`, `TRANSLITERATION`, or `OTHER_NAME` for a printed name that is not a spelling of it. Postgres type `personnamespellingkind`. |
| `note` | str | The sentence the person page shows. Each source is a `[name](link)` link to an https address or a `/reports/` page. |
| `person_id` | int | FK → `Person.id`. |

### PersonRedirect

One row per person id that a stage 9 merge deleted, written in the merge's transaction. The site answers `/people/{old_person_id}` with a 301 to the kept person's page. Rows are one hop: when a kept person later loses a merge, stage 9 moves the rows that named it. Only stage 9 writes the table, and only `script.py` runs stage 9, as the owner role; `hansard_refresh` has no grant on it. The site's API reads `old_person_id` and `person_id` through a column grant.

| Field | Type | Meaning |
|---|---|---|
| `old_person_id` | int | Primary key. The deleted person's id. No foreign key, because that row is gone. |
| `old_canonical_name` | str | The deleted person's `canonical_name` at the merge. |
| `created_at` | datetime | When stage 9 wrote the row. |
| `person_id` | int | FK → `Person.id`. The person the old id now opens. |

### Bill

One row per bill, grouped by `services/bill.py` from the `bill` and `bill-intro` reports and reports of another type whose title ends in Bill and which hold a reading line. Two groups become one bill when a head (not passed, with a first reading) and a tail (passed, without one) are 1 to 800 days apart, their title keys are at least 0.85 similar, no other head claims the tail, and no Supplement entry of the tail's title published between them carries another number.

| Field | Type | Meaning |
|---|---|---|
| `title` | str | Title as the group's last report prints it. |
| `title_key` | str | Lower case letters and digits of the title. |
| `first_sitting_date` | datetime | Bill's first sitting date. |
| `last_sitting_date` | datetime | Bill's last sitting date. |
| `is_passed` | bool | The group closes on a third-reading line, a Budget debate report linked to a 1955 to 1958 Appropriation bill holds its third-reading line, or `data/hand_kept_passed_bills.json` names the bill with the line, Legislative History entry or Act number that shows it passed (`apply_bill_fixes`). |
| `bill_number` | str | `N/YYYY`, indexed. Supplement number of the one entry whose title key equals the bill's (less a leading "the") and whose window holds one of the bill's first readings: the 35, 18, 9, or 4 days before the listing's publication date by era, or a day either side of the eGazette's printed first reading. Set only when one distinct number matches the bill and that number matches one bill, with the listing preferred where both sources agree. |
| `bill_number_source` | BillNumberSource | `BillNumberSource`, Postgres type `billnumbersource`: `BILLS_SUPPLEMENT_LISTING` or `EGAZETTE_BILLS_SUPPLEMENT` for the window rule above; `LEGISLATIVE_HISTORY` for the number the bill's Act's Legislative History entry prints, set by `apply_bill_fixes` when the bill has no number, the number's year (1955 on, the Legislative Assembly's first year) is the year of its first sitting, and no other bill holds or is printed with it; `BILLS_SUPPLEMENT_TITLE_AND_YEAR` for a listing number no bill holds, given by `apply_bill_fixes` to the one unnumbered bill of its title first sitting in its year. |
| `bill_class` | BillClass | `BillClass`, Postgres type `billclass`: `SUPPLY` for a supply or appropriation title, `REPEAL` for a repeal title that is not an amendment, otherwise NULL. |
| `act_number` | str | `N/YYYY`. Act number of the Acts Supplement entries whose title key equals a passed bill's and whose publication date falls from one day before to 120 days after the bill's last report. Set only when exactly one distinct Act number matches. It claims that the bill became an Act that was published, whose text the project does not hold, and says nothing about whether the Act is in force. |
| `act_number_source` | ActNumberSource | `ActNumberSource`, Postgres type `actnumbersource`: `ACTS_SUPPLEMENT_LISTING`. |
| `repealed_act_url` | str | Singapore Statutes Online (SSO) page of a repealed, spent, expired, or omitted Act. Set for a passed bill when exactly one distinct SSO code of `RepealedActEntry` rows has the bill's loose title key (status words removed) and fits its dates: an amendment bill must be enacted by its first report's year and repealed on or after its last report; any other bill must be enacted in its first or last report's year. It says only that the bill's title matches an Act SSO lists as repealed, spent, expired, or omitted and that the bill's dates fit that Act's enactment year and life. The earlier name of an Act in `data/hand_kept_repealed_act_names.json` matches the same way. |
| `repealed_act_url_source` | RepealedActUrlSource | `RepealedActUrlSource`, Postgres type `repealedacturlsource`: `REPEALED_ACTS_LISTING`, or `HAND_KEPT_EARLIER_NAME` when the bill matched an earlier name in `data/hand_kept_repealed_act_names.json`. |
| `bill_text_url` | str | Link to the Bill's text as first introduced, from the entry that gave `bill_number`: `https://sso.agc.gov.sg` plus the SSO Bills Supplement listing's link when the number comes from the listing, or the eGazette Bills Supplement PDF address (`EgazetteSupplement.url`) when it comes from the eGazette. For a `LEGISLATIVE_HISTORY` number, the listing entry of that number, else the eGazette one, else NULL. The listing starts in 1961, so a number of 1955 to 1960 has NULL. NULL when the bill has no number. Set by `apply_act_links`; the daily refresh inserts a new bill with it NULL. |
| `passed_bill_id` | int | FK → `Bill.id`, indexed. Set on a Bill that lapsed, to the later Bill of the same Act that passed. Set by `scripts/apply_hand_kept_lapsed_bills.py` from `data/hand_kept_lapsed_bills.json`, which names each Bill by its title and the SPRS id of its first report. NULL for every other Bill, and for a lapsed Bill the file does not list. The daily refresh inserts a new Bill with it NULL and never changes it. |

### BillReport

One row per report of a bill, unique on `bill_id` and `report_id`. A report belongs to one bill, because the grouping reads one title key per report.

| Field | Type | Meaning |
|---|---|---|
| `bill_id` | int | FK → `Bill.id`. |
| `report_id` | int | FK → `Report.id`. |
| `role` | BillReportRole | `BillReportRole`, Postgres type `billreportrole`: `READING` for a report grouped as a reading of the bill, `BUDGET_DEBATE` for a `budget` report (the Budget Statement, a Committee of Supply head, the Estimates) attached to the year's Supply Bill, so a reader can tell a head's debate from a reading. |

### BillKey

One row per bill, giving its lasting key because `bill.id` does not survive a rebuild.

| Field | Type | Meaning |
|---|---|---|
| `bill_key` | str | The SPRS `report_id` of the bill's first `READING` report, ordered by sitting date and then by SPRS id in byte order. A `BUDGET_DEBATE` report never gives it. Unique, an FK → `Report.report_id`. |
| `act_count` | int | Number of distinct Acts with a linked Legislative History entry on the bill or whose own `bill_id` is the bill, 0 meaning none. The daily job inserts a new bill's row with 0, and a bill the daily job joins a report to without a row gets none. |
| `bill_id` | int | Unique, an FK → `Bill.id`. |

### BillReportSpeaker

One row per Member and report of a bill, unique on `sprs_report_id` and `speaker_id`. It holds SPEECH rows with a `speaker_id` in a report joined to a bill through `billreport`, and no bill reference, so a regroup does not touch it.

| Field | Type | Meaning |
|---|---|---|
| `speech_count` | int | Number of speech rows. |
| `first_ordinal` | int | The `speech.ordinal` of the Member's first SPEECH row in the report. |
| `printed_speaker` | str | That row's label. |
| `sprs_report_id` | str | Indexed FK → `Report.report_id`. |
| `speaker_id` | int | Indexed FK → `Speaker.id`. |

### BillStageLine

One row per printed line and stage that proves a stage of a bill's passage, unique on `sprs_report_id`, `ordinal`, and `stage`. Only a PROCEDURAL or UNCLASSIFIED row proves a stage, and committee stage gets no row.

| Field | Type | Meaning |
|---|---|---|
| `stage` | BillStage | `BillStage`, Postgres type `billstage`: `FIRST_READING`, `SECOND_READING_ORDER`, `SECOND_READING_AGREED`, `THIRD_READING`, or `THIRD_READING_ORDER` (a line that opens "Order for Third Reading read", the order that opens a Bill's return from a Select Committee or the third reading itself). |
| `printed_text` | str | The printed line. |
| `ordinal` | int | The `speech.ordinal` of the row that prints the line. |
| `sprs_report_id` | str | Indexed FK → `Report.report_id`. |

### SelectCommitteeReport

One row per report in Parliament's list of reports under "Select Committee on Bills" (`https://sprs.parl.gov.sg/selectcommittee/`), stored as the list prints it. `refresh_select_committee_reports.py` inserts a row for each report whose Parliament id is not stored and never updates a stored row. The PDF, its size and its path are not stored.

| Field | Type | Meaning |
|---|---|---|
| `parliament_report_id` | int | Parliament's id of the report (`reportId` in the list). Unique. |
| `printed_title` | str | The title as the list prints it, in capitals. |
| `presentation_date` | date | The date the list gives, which is often not a sitting day, because the Clerk of Parliament receives papers outside sittings. |
| `printed_parliament` | str | The Parliament as the list prints it, such as "Eighth Parliament" or "Singapore Legislative Assembly". |
| `printed_session` | str | The session as the list prints it. |

### SelectCommitteeReportBill

One row per Select Committee report and Bill it names, unique on `select_committee_report_id` and `bill_id`. A report on several Bills has several rows. Report 199, an evidence volume, has none (`docs/data-loss-register.md`).

| Field | Type | Meaning |
|---|---|---|
| `rule` | SelectCommitteeLinkRule | `SelectCommitteeLinkRule`, Postgres type `selectcommitteelinkrule`: `BILL_NUMBER` when every Bill number the printed title carries resolves to one stored `bill.bill_number` whose window holds the presentation date, `TITLE_DATE` when the cleaned title equals one Bill's title inside that window, and `HAND_KEPT` for an entry of `data/hand_kept_select_committee_reports.json`. The window runs from 30 days before the Bill's first sitting to 400 days after its last. |
| `select_committee_report_id` | int | FK → `SelectCommitteeReport.id`. |
| `bill_id` | int | Indexed FK → `Bill.id`. `apply_act_links.py` deletes the rows of a Bill it removes, and the next `refresh_select_committee_reports.py --commit` links the report again. |

### BillAssent

One row per Bill that an "Assents to Bills Passed" notice (`report_type` `atbp`) says received assent, unique on `bill_id`. A notice up to May 2012 is text in `report.markdown_content`; from 10 September 2012 its lines are the items of `sitting.a2b`, and `report_id` is the sitting's `atbp` report, whose text is null. `apply_bill_assents.py` reads each printed line of a notice and stores it on a Bill only when the line's assent date falls between 300 days before and 60 days after the notice's sitting, the line's title key equals the Bill's, the Bill's latest third reading falls on or up to 200 days before the assent date, the line is the first one of that title after the third reading, and no other Bill claims it. It refuses a line whose assent date falls outside that range around its notice (a misprinted year), a line for which no Bill of this title key was read a third time in the 200 days before, a line two Bills claim, an unnumbered line whose numbered sibling (such as "(Amendment No. 2)") passed in that window and has no line of its own, and a line dated after the Acts Supplement published the Bill's Act. An Act's number does not settle the year of assent: a Bill read a third time in one year and assented in the next took the third reading's year until at least 1987, and the assent's year from 1990. The Governor's messages of 1955 and 1956 name each Bill by its long title ("An Ordinance to ...") instead. Such a line goes to a Bill only when, with bracketed citations and every character but letters dropped, its long title equals the one long title quoted before the first reading in the Bill's earliest reading report that prints one, exactly one Bill first sitting on or before the assent date has that long title, its latest third reading falls on or up to 200 days before the assent date, and no title line took the Bill. It claims only that the notice prints the Bill's title or long title under an assent date; it says nothing about when the Act came into force. A Bill without a third reading gets no row.

| Field | Type | Meaning |
|---|---|---|
| `printed_title` | str | The title as the notice prints it, or for a 1955 or 1956 message its long title, such as "An Ordinance to amend the Civil Law Ordinance (Chapter 42)". |
| `printed_date` | str | The date as the notice prints it, such as "13th July, 1962". Empty on an `a2b` line whose date is blank; its `assent_date` is then the date printed on the first line of its group. |
| `assent_date` | date | The date read from `printed_date`, or for a blank `a2b` date the printed date of the group above it. |
| `assent_date_kind` | BillAssentDateKind | `BillAssentDateKind`, Postgres type `billassentdatekind`: `ASSENT_DAY` when the notice gives the day of assent (every `a2b` line), `MESSAGE_DAY` when it gives only the date of the message (1956 and 1957) or the day the Speaker received it (two notices of 1956), so the assent was on or before it. A date the message cites, such as that of a letter it answers, is not read. |
| `source` | BillAssentSource | `BillAssentSource`, Postgres type `billassentsource`: `ASSENTS_TO_BILLS_PASSED`. |
| `bill_id` | int | Unique FK → `Bill.id`. `apply_act_links.py` deletes the row of a Bill it removes, and the next `apply_bill_assents.py --commit` stores it again. |
| `report_id` | int | Indexed FK → `Report.id`. The notice, the earliest one when two print the same line. |

### Act

One row per Act of the SSO harvest, and one per Act a later harvest no longer lists that the SSO Repealed Acts listing holds, kept so its address stays. The Act's text is not stored (`docs/data-loss-register.md`).

| Field | Type | Meaning |
|---|---|---|
| `sso_code` | str | Unique SSO code. |
| `title` | str | Title as the SSO browse page prints it. |
| `bill_link_source` | BillLinkSource | `ACT_TITLE_THIRD_READING_YEAR` when `bill_id` is set, otherwise NULL. |
| `bill_id` | int | Indexed FK → `Bill.id`. Set only for an Act with no Legislative History whose title ends in "Act YYYY": the one bill whose title key is the Act's title with "Act YYYY" read as "Bill" and which has a third reading report dated in year YYYY. It says only that the bill's title and the year of its third reading match the Act. An Act with history entries links its bills through them and keeps this NULL. |
| `repealed_act_entry_id` | int | Indexed FK → `RepealedActEntry.id`. Set when the Act is absent from the latest harvest and the listing entry of its SSO code prints its title once the status words are removed; NULL for an Act of the harvest. The entry holds the status as printed and the link to SSO's repealed copy. |

### ActHistoryEntry

One row per entry of an Act's Legislative History, unique on `act_id` and `ordinal`.

| Field | Type | Meaning |
|---|---|---|
| `act_id` | int | FK → `Act.id`. |
| `ordinal` | int | Order within the Act. Unique with `act_id`. |
| `printed_text` | str | Entry as printed, with page-break noise removed. |
| `printed_law_number` | str | Printed law number. |
| `printed_title` | str | Printed title. |
| `printed_bill_number` | str | Only an `N/YY` or `N/YYYY` form, as printed. |
| `first_reading_date` | date | First reading date, NULL where the source prints no usable date. |
| `second_reading_date` | date | Second reading date, NULL where the source prints no usable date. |
| `third_reading_date` | date | Third reading date, NULL where the source prints no usable date. |
| `commencement_date` | date | Commencement date, NULL where the source prints no usable date. |
| `kind` | ActHistoryEntryKind | `ActHistoryEntryKind`, Postgres type `acthistoryentrykind`. |
| `bill_id` | int | FK → `Bill.id`, NULL when no bill matches. |
| `bill_link_source` | BillLinkSource | `BillLinkSource`, Postgres type `billlinksource`, saying which reading date, the looser title rule, or a hand-kept link matched. An entry whose printed third-reading date names another bill of the same looser title key carries THIRD_READING_DATE or LOOSE_TITLE_READING_DATES for that bill, whichever key it shares (`scripts/apply_third_reading_act_links.py`). `ACT_TITLE_THIRD_READING_YEAR` is a value of the type for `Act.bill_link_source` and never appears on an entry. `SIMILAR_TITLE_READING_DATES` stays a value of the type for rows stored before the similarity rule was removed; `scripts/apply_hand_kept_act_links.py` relabels the eight that need it. |

### BillsSupplementCapture

One row per Internet Archive capture of an SSO Bills Supplement listing page, as received.

| Field | Type | Meaning |
|---|---|---|
| `original_url` | str | Original listing address. |
| `archive_timestamp` | str | Internet Archive timestamp. |
| `capture_url` | str | Unique capture address. |
| `content` | str | Page content as received. |

### BillsSupplementEntry

One row per listing row across the captures, unique on `bill_number` and `link`.

| Field | Type | Meaning |
|---|---|---|
| `printed_title` | str | Title as printed. |
| `printed_number` | str | "Bill N of YYYY" as printed. |
| `link` | str | Link as printed. |
| `pdf_link` | str | PDF link as printed. |
| `pdf_size` | str | PDF size as printed. |
| `bill_number` | str | `N/YYYY`. |
| `publication_date` | date | The link's DocDate. |
| `capture_id` | int | FK → `BillsSupplementCapture.id`. |

### ActsSupplementCapture

One row per Internet Archive capture of an SSO Acts Supplement listing page, as received.

| Field | Type | Meaning |
|---|---|---|
| `original_url` | str | Original listing address. |
| `archive_timestamp` | str | Internet Archive timestamp. |
| `capture_url` | str | Unique capture address. |
| `content` | str | Page content as received. |

### ActsSupplementEntry

One row per listing row across the captures, unique on `act_number` and `link`.

| Field | Type | Meaning |
|---|---|---|
| `printed_title` | str | Title as printed. |
| `printed_number` | str | "Act N of YYYY" as printed. |
| `link` | str | Link as printed. |
| `pdf_link` | str | PDF link as printed. |
| `pdf_size` | str | PDF size as printed. |
| `act_number` | str | `N/YYYY`. |
| `publication_date` | date | First eight digits of the link's DocDate, never the `/Published/` segment, which is a revised-edition date. |
| `commencement_date` | date | Day the Act came into operation, the first one where it started in stages, as its Acts Supplement page prints it. NULL where nobody has looked, or the page prints none (`docs/data-loss-register.md`). |
| `capture_id` | int | FK → `ActsSupplementCapture.id`. |

### RepealedActsCapture

One row per copy of the SSO Repealed Acts listing page. Three are Internet Archive captures, as received. The fourth was saved from a browser on 23 December 2026 and keeps only the page title and the listing table.

| Field | Type | Meaning |
|---|---|---|
| `original_url` | str | Original listing address. |
| `archive_timestamp` | str | Internet Archive timestamp. For the browser copy, the UTC time it was saved, in the same form. |
| `capture_url` | str | Unique capture address. For the browser copy, the listing address with the time it was saved after a `#`. |
| `content` | str | Page content as received, or the title and table of the browser copy. |

### RepealedActEntry

One row per Act across the captures, unique on `sso_code`.

| Field | Type | Meaning |
|---|---|---|
| `printed_title` | str | Title with its `(Repealed)`, `(Spent)`, or `(Omitted)` status as printed. |
| `printed_chapter` | str | "Cap. 2" as printed, NULL where the capture prints no chapter. |
| `link` | str | Link to the Act. |
| `sso_code` | str | Code in the link's path. Unique. |
| `enactment_year` | int | Trailing four digits of the code, NULL where it has none. |
| `repeal_date` | date | The 8 digits after `/Repealed/` in the link. |
| `last_version_date` | date | First eight digits of the link's DocDate. |
| `commencement_date` | date | Day the Act came into operation, the first one where it started in stages. NULL where no source gives a date (`docs/data-loss-register.md`). |
| `commencement_law_number` | str | Printed law number of the Act, such as "Ordinance 14 of 1963". Set with `commencement_date`. |
| `commencement_source` | RepealedActCommencementSource | `RepealedActCommencementSource`, Postgres type `repealedactcommencementsource`: `LEGISLATIVE_HISTORY` (an entry of a current Act's Legislative History) or `REVISED_EDITION` (the date printed in square brackets under the long title). |
| `commencement_source_url` | str | Internet Archive address of the revised edition. NULL for `LEGISLATIVE_HISTORY`; `data/repealed_act_commencements.json` names the current Act. |
| `capture_id` | int | FK → `RepealedActsCapture.id`. |

### EgazetteSupplement

One row per eGazette Bills or Acts Supplement PDF fetched by `scripts/fetch_egazette_supplements.py`. The PDF stays a file outside the repository.

| Field | Type | Meaning |
|---|---|---|
| `url` | str | Unique PDF address. |
| `year` | int | Supplement year. |
| `supplement_kind` | EgazetteSupplementKind | `EgazetteSupplementKind`, Postgres type `egazettesupplementkind`: `BILLS` or `ACTS`. |
| `number` | int | File's number in its year. |
| `file_path` | str | Path to the PDF file. |
| `size_bytes` | int | File size in bytes. |
| `sha256` | str | File hash. |
| `fetched_at` | datetime | When the PDF was fetched. |
| `printed_title` | str | Read from the first pages. |
| `printed_bill_number` | str | Read from the first pages. |
| `bill_number` | str | `N/YYYY`, read from the first pages. |
| `first_reading_date` | date | Read from the first pages. |
| `passing_date` | date | For an Acts Supplement, read from the first pages, NULL where the PDF prints none. |
| `printed_act_number` | str | For an Acts Supplement, read from the first pages, NULL where the PDF prints none. |
| `bill_id` | int | For an Acts Supplement, FK → `Bill.id`. Set when exactly one bill carries its bill number and a third-reading report of that bill falls on the printed passing date. |
| `bill_link_source` | BillLinkSource | `BILL_NUMBER_PASSING_DATE` for that Acts Supplement link. |

### AttachedFile

One row per file a sitting lists, read from `sitting.annexures` and `sitting.vernaculars`. A list entry with the same kind, title and printed path as an earlier one is stored once, keeping the lowest SPRS file id. See [ADR 0020](adr/0020-attached-file-pointers.md). `services/attached_file.py` reads the file entries.

| Field | Type | Meaning |
|---|---|---|
| `kind` | AttachedFileKind | `ANNEX` for an annexure entry, `VERNACULAR` for a vernacular entry. Unique with `sitting_id` and `sprs_file_id`. Postgres type `attachedfilekind`. |
| `sprs_file_id` | int | The entry's `annexureID` or `vernacularID`. |
| `printed_title` | str | The title as the list prints it. |
| `printed_file_path` | str | The path as the list prints it, under `solr_files/`. |
| `file_name` | str | The file name as the list prints it. |
| `section_type` | str | The annexure entry's `sectionType`. `NULL` on a vernacular entry and where the entry has none. |
| `download_value` | str | The part of the path after `solr_files/`, which is the `value` of the file's download address. `NULL` for the placeholder `vernacular-null`, which is the source's word for no file. |
| `sitting_id` | int | FK → `Sitting.id`. |

### AttachedFilePointer

One row per download link in a report's raw HTML, numbered in reading order. The link text and address are stored as printed. The speech row and the listed file are optional ties, set by `scripts/apply_attached_files.py` and by the daily refresh. See [ADR 0020](adr/0020-attached-file-pointers.md).

| Field | Type | Meaning |
|---|---|---|
| `ordinal` | int | The link's position in the report, from 1. Unique with `sprs_report_id`. |
| `printed_text` | str | The link text as printed. |
| `href` | str | The link's `href` as printed. |
| `shape` | AttachedFilePointerShape | The form of the address: `DATED` (a dated folder and an `annex-` or `vernacular-` name), `PDFS` (under `PDFs/`) or `SECTION_FILE` (a numbered section file). Postgres type `attachedfilepointershape`. |
| `download_value` | str | The address after `download?value=`. `NULL` for the placeholder `vernacular-null`. |
| `speech_ordinal` | int | The `speech.ordinal` of the row that holds the link's words, in the same report. `NULL` where the words cannot be matched to exactly as many rows as the report's text has occurrences. It is a position, not a foreign key, so a write that renumbers speech rows has to run `scripts/apply_attached_files.py` again. |
| `paragraph_tie_rule` | ParagraphTieRule | How sure the paragraph tie is: `ONLY_OCCURRENCE`, `EVERY_OCCURRENCE_A_LINK`, or `OCCURRENCE_BESIDE_PLAIN_TEXT`. `NULL` when `speech_ordinal` is. Postgres type `paragraphtierule`. |
| `sprs_report_id` | str | FK → `Report.report_id`. |
| `attached_file_id` | int | FK → `AttachedFile.id`. Set when exactly one stored file has the pointer's `download_value`, otherwise `NULL`. |

### AttachedFileAddressCheck

One row per address per check: what SPRS answered when asked for the file at a stored `download_value`, and the finding `scripts/check_attached_file_addresses.py` reads from that answer. A later check adds rows and never changes a stored one. It has no foreign key, because one address can sit in `attached_file` and `attached_file_pointer` rows alike. `scripts/apply_attached_file_address_checks.py` writes it from a results file. It holds two runs: the 9 November 2026 sample of 300 addresses (its 299 stored addresses, all given the run's start time, 16:15:15 +08:00, because the sample file has no time per address) and the full run of 13 to 29 November 2026 (3,774 addresses, each with the time it was asked). That is one row for each of the 4,073 stored addresses. See [ADR 0020](adr/0020-attached-file-pointers.md).

The site treats an address as not served when its latest check, the row with the latest `checked_at`, has finding `FAILED`.

| Field | Type | Meaning |
|---|---|---|
| `download_value` | str | The address asked for, as `attached_file.download_value` and `attached_file_pointer.download_value` hold it. Unique with `checked_at`. |
| `status_code` | int | The HTTP status SPRS answered with. |
| `content_type` | str | The answer's `Content-Type` header, NULL where it sent none. |
| `content_disposition` | str | The answer's `Content-Disposition` header, NULL where it sent none. |
| `checked_at` | datetime | When the address was asked, with its time zone. |
| `is_body_empty` | bool | Whether the first chunk of the answer's body was empty. |
| `finding` | AttachedFileAddressFinding | `ANSWERED`, `UNPROVEN` (a `.htm` address that SPRS answers as it answers a made-up one) or `FAILED` (status 400 or more, an empty body, or any other address SPRS answers as it answers a made-up one). Postgres type `attachedfileaddressfinding`. |

### LeavePeriod

One row per leave period, grouping the permission list's repeated printings of that leave at each sitting it covers. A printing with a name and a start date joins the period with the same name (spacing and case folded), start date, and end date. A printing with no name or no start date is a period of its own.

| Field | Type | Meaning |
|---|---|---|
| `period_key` | str | Unique. The folded name, the start date, and the end date, or `entry|sitting id|ordinal` for a printing with no name or no start date. |
| `name` | str | The name of the first printing of the period: the printed name, or the name carried from the row above. NULL when the printing has none. |
| `start_date` | date | The first day of the leave. For an open-ended grant of the older sections it is the date the grant prints ("letter dated 31st January, 1964"), or else the date of the sitting that printed it. NULL when the entry's dates were not read. Indexed. |
| `end_date` | date | The last day of the leave. NULL for an entry that gives no end ("Till further notice", an open-ended grant of the older sections, and a start date with no end) and when the dates were not read. |
| `end_text` | str | The words printed in place of an end date: the structured list's ("Till further notice"), or the end words of an open-ended grant in the older sections ("until such time as he is able to be present", 28 November 1963 and 10 June 1964). Never read as a date. NULL elsewhere. |

### LeavePeriodPrinting

One row per date a permission entry prints at a sitting. A line that prints three dates makes three rows. Sittings from 10 September 2012 take their rows from the structured permission list (`Sitting.ptba_list`). Earlier sittings take them from the permission section of `Sitting.markdown_content`, read by `services/leave_section.py`. A section is a list of entries, a table, or one sentence that grants permission to one Member ("I have granted permission to Dr Chew Chin Han (Tampines) to be absent from the sitting of Parliament today, the 2nd November, 1967")). A sentence that names two Members is not read, and `scripts/check_leave_sections.py` lists its sitting.

| Field | Type | Meaning |
|---|---|---|
| `ordinal` | int | Order of the printing in its sitting, counted by printing and not by line, so a cell that names two Members takes two. Unique with `sitting_id`. |
| `sitting_date` | date | Date of the sitting that printed the entry. |
| `printed_name` | str | The name as printed, with its title, up to the constituency bracket. A structured-list cell that prints two Members, each after a title, makes one row per name with the same dates. In a granting sentence it is the name after "granted permission to", or the bracket's text where the sentence prints the office with the name in a bracket (`the Prime Minister ( Mr Lee Kuan Yew)`). NULL for a printed blank and for a line whose name cannot be trusted. |
| `carried_name` | str | The printed name of the nearest named row above, for a row with a blank name. Never set beside `printed_name`. |
| `printed_from` | str | The words the date reader read for the start, after the misprint list of `data/leave_date_misprints.json`. In the older sections it is NULL where the misprint list changed those words, and for an `UNREAD` entry. For a single day or a day list it holds the matched day item and `printed_to` is NULL, and for a duration or an entry with a start only it holds the start date's words. |
| `printed_to` | str | The words the date reader read for the end, on the same terms as `printed_from`. A dash in the To column of a table is kept as printed. |
| `printed_line` | str | The whole line of an older section as printed, with wrapped lines joined by one space. NULL for the structured list. |
| `printed_heading_from` | str | The heading printed over the From column: the structured list's heading, or the first year group of a table heading in the older sections. NULL elsewhere. |
| `printed_heading_to` | str | The heading over the To column, on the same terms. |
| `office_printed` | str | The office as printed. See `office_source`. It is the office at the sitting that printed the list, which may differ from the office held during the leave. |
| `entry_format` | LeaveEntryFormat | `STRUCTURED_LIST`, `PROSE_RANGE`, `PROSE_SINGLE_DAY`, `PROSE_DAY_LIST`, `PROSE_DURATION`, `PROSE_MIXED`, `TABLE_ROW`, or `UNREAD` for an entry no rule reads. `PROSE_DURATION` also holds an entry with a start only, and an open-ended grant ("Absent from all future Assembly sittings until such time as he is able to be present"). Postgres type `leaveentryformat`. |
| `name_source` | LeaveNameSource | `PRINTED`, `CARRIED_FROM_ROW_ABOVE`, or `NONE`. |
| `year_source` | LeaveYearSource | `NEAREST_TO_SITTING` for a printed day and month placed in the year nearest the sitting, `PRINTED_IN_ENTRY` for a year the entry prints, `PRINTED_COLUMN_HEADING` for a table row placed in a year of its heading. NULL when no dates were read, and for an open-ended grant whose start is its sitting's date, because no date is printed. |
| `speaker_link_source` | LeaveSpeakerLinkSource | `ROSTER_NAME` for a name that equals a roster name of the sitting's Parliament, or a spelling `PersonNameSpelling` lists for that Member, once the title is dropped, or `SITTING_ATTENDANCE_ENTRY` for a name the sitting's attendance entries give to one Member, the two names read alike once the full stops after initials are dropped (the table prints "David T E Lim", the attendance list "David T. E. Lim"). Before either lookup the name drops honour letters after a comma or full stop (`, P.B.M`, `, B.B.M., J.P`), the titles `A/P` and `Radm`, and reads `Md` as `Mohd`. A printed name that `data/leave_name_misprints.json` lists is looked up as the reading the file gives. `ROSTER_NAME` also covers a name the strict division resolver gives to one roster name of the Parliament: the name without `bin`, the roster's inverted form, or a hand-kept name in `utils/speaker_resolution.py`. For a sitting of the Legislative Assembly (Parliament 0) that resolver is tried on the rosters of Parliaments 0 to 3, and links only when every roster that gives the name gives the same person, as the division vote reader does. When the resolver finds no roster name, `ROSTER_NAME` also covers one that reads the same once apostrophes, backticks, full stops, commas, question marks and hyphens are set aside, and `bin`, `binte` and a middle `Haji` are dropped, with the words in the roster's order or its inverted form ("Dr Hu Tsu Tau Richard" for "Hu Tsu Tau, Richard"). When no rule above links the name, `SITTING_ATTENDANCE_ENTRY` also covers a short form: a name of two or more words, in any order, that exactly one Member on the sitting's attendance list holds whole, either in the name the entry prints or in the linked Member's roster name ("BG George Yeo" for "Yeo Yong-Boon, George"). A word matches only the same whole word. Titles are dropped first, the Mohamed spellings read alike, and `Haji`, `bin` and `Dato` are left out, as the division vote reader does. When no rule above links the name, `ROSTER_NAME` also covers a whole roster name that reads the same once Mohd, Muhammad, Muhamad, Mohamad, Mohammed, and Mohammad read as Mohamed. `NEAR_MISS` is tried last, for a misspelt name ("Mr Ivan C. Baptist" links to Ivan Baptist), with the slips, the name lengths, the margin and the cut after 13 August 2012 that `DivisionVote` describes. Members the sitting's other leave names link to stay candidates, and the name stays unlinked when another unlinked name of the same leave list, or an attendance entry linked to no one, is within 2 slips of it, or when a person on another attendance list of the same Parliament, but not on this one, is as near to it as the Member or nearer. NULL when no link was made. A short form that two entries hold stays unlinked, even when one of the two entries has no Member. Never part of a word, and never a single word such as a surname alone. |
| `office_source` | LeaveOfficeSource | `PRINTED_ON_ENTRY` for an office the entry's own line prints, `ATTENDANCE_LIST` for the office the sitting's attendance entry prints for the linked Member. NULL when none. |
| `is_covering_sitting` | bool | Whether the printing's dates cover its own sitting date. A printing with no end date covers its sitting when it starts on or before it, so an open-ended grant is true at the sitting that printed it. NULL when no start date was read. |
| `sitting_id` | int | FK → `Sitting.id`. |
| `leave_period_id` | int | FK → `LeavePeriod.id`. |
| `speaker_id` | int | FK → `Speaker.id`. NULL when no link was made. |

### SeatHolding

One row per Member and division, built from the attendance rows that have a `speaker_id` and a constituency label. The labels `Nominated Member`, `Nominated`, `Non-Constituency Member`, `ex-officio`, and `Acting` are seat types and make no row. The dates bound the Member's sittings in the division. They do not show an unbroken term, and `sitting_count` counts the sittings in between.

| Field | Type | Meaning |
|---|---|---|
| `division_key` | str | The label folded: separators to one space, a trailing GRC or SMC dropped, lower case. Unique with `speaker_id`. |
| `location_name` | str | The label as printed at the Member's first sitting in the division. |
| `first_sitting_date` | date | Member's first sitting with this division. |
| `last_sitting_date` | date | Member's last sitting with this division. |
| `sitting_count` | int | Number of distinct sittings with this division. |
| `speaker_id` | int | FK → `Speaker.id`. |

### Division

One row per recorded vote. The counts come from the line the Hansard prints ("The House divided: Ayes, 10; Noes, 3", or "Aye, 1" in the singular for a lone Member) or from a spoken total ("There are 11 Ayes and 3 Noes"), or from a minutes file for a division only the minutes show. `printed_counts` keeps the text the counts were read from. A division with `count_source` MINUTES has no report, no speech row and no `report_division_number`. A division whose record prints no name list has `list_status` NOT_PRINTED.

| Field | Type | Meaning |
|---|---|---|
| `sitting_date` | date | The sitting the vote took place in. |
| `parliament_number` | int | The Parliament of that sitting. |
| `report_division_number` | int | The division's number within its report, in speech order. Unique with `sprs_report_id`. NULL for a minutes-only division. |
| `speech_ordinal` | int | The `speech.ordinal` of the row that prints the counts. NULL for a minutes-only division. |
| `count_source` | DivisionCountSource | `PRINTED_LINE` for a printed counts line, `SPOKEN_TOTAL` for a total spoken in a speech row, `MINUTES` for a division only the minutes show. Postgres type `divisioncountsource`. |
| `printed_counts` | str | Counts as the source prints them. |
| `ayes`, `noes`, `abstentions`, `absent`, `paired` | int | The counts the source gives. NULL where it gives none. |
| `list_status` | DivisionListStatus | `NOT_PRINTED` when the record prints no list, `STORED` when the names were read and add up to the printed count on every side the line prints a count for (Ayes, Noes, and Abstentions with no printed count must hold no names; Absent and Paired names under a side with no printed count are stored without a count to check them), `COUNTS_DISAGREE` when they do not (counts and `printed_list` are kept, no vote rows), `LAYOUT_UNREADABLE` when the list's shape is not one the reader handles. Postgres type `divisionliststatus`. |
| `printed_list` | str | List as printed. NULL when the record prints none. |
| `question_text` | str | The printed words that put the question the division decided, read by rule from the division's report (`services/division_question.py`): a put line ("Question put, "That the Bill be now read a Second time.""), the chair stating the question ("The Question is, ..."), or, with source `MOTION_MOVED`, the motion moved just before the division. Where the chair restates the question after a put line that states the motion (as when declaring the count), the put line is stored. Where the put line ends in a comma or colon, or a quotation it opens is still open, the rows it runs on into are joined with a newline; a motion printed below it as a block of rows with no speaker keeps every row of the block. Emphasis and footnote marks the converter wrote are dropped (see the data loss register). NULL when `question_source` is `NOT_READ`. |
| `question_speech_ordinal` | int | The `speech.ordinal` of the row that holds the put line, the chair's statement or the motion moved. NULL when `question_source` is `NOT_READ`. |
| `question_source` | DivisionQuestionSource | `PUT_LINE` for a printed line that puts the question ("Question put", "Question again put", "Main Question, as amended, put", "On question put"), `CHAIR_STATEMENT` for the chair stating it in a speech row ("The Question is, ..."), `MOTION_MOVED` when neither is printed and a motion moved or read out is the last thing before the division with no decision between them, `NOT_READ` when none of these is found. The reader looks back from the count row to the previous division's count row in the same report, over at most 15 speech rows (rows after "The House divided" or "Division taken" do not count), and stops at a question decided on the voices ("put and agreed to") or a decision line ("Bill accordingly read a Second time"). Default `NOT_READ`, which every minutes-only division holds. Postgres type `divisionquestionsource`. |
| `question_referred_text` | str | Set only when `question_text` states no motion (it holds no "That"): "Question put.", "Question put on the amendment", "Original Question, as amended, put". The motion the line refers back to, read from the same report: a footnote printed after the line ("*The motion reads as follows:"), else looking back over at most 40 speech rows for the chair stating a question with a "That" clause or reading out a motion in quotation marks, a member moving ("I beg to move", "I have to move", "I formally move", "I move") a motion that opens with "That" or a quotation, or an amendment that opens with "In" or "To", on the same row or on the mover's rows just below ("Sir, I beg to move," over "That ..."; a motion that ends a row in a colon or semicolon runs on into the next). A line about the motion as amended takes only the chair's statement. NULL when the rule finds none. |
| `question_referred_speech_ordinal` | int | The `speech.ordinal` of the first row `question_referred_text` was read from. Set exactly when `question_referred_text` is set. |
| `sprs_report_id` | str | FK → `Report.report_id`. NULL for a minutes-only division. |

### Minutes

One row per sitting date: the Votes and Proceedings file that records what the House did at the sitting, divisions included. The text is kept as the extractor returned it. The daily step also keeps the bytes of each file it fetches, because a new file may later exist only at its live address; the backfill stores none, and its files stay on the build host and in the Internet Archive. `status` is one of `NOT_YET_LISTED` (a sitting with no file listed yet), `LISTED` (the index lists a file and its text is not stored yet), `TEXT_STORED`, `FILE_NOT_FOUND`, and `NEEDS_REVIEW` (the file could not be read, or is a Word file; `status_note` says why). Each row comes from the live index page, an Internet Archive capture of the index (`MinutesIndexCapture`, kept as received), or an archived file listing, and `index_source` says which. `MinutesIndexCapture` has one row per capture of the Votes and Proceedings index page: `original_url`, `archive_timestamp`, a unique `capture_url`, and the page `content`.

| Field | Type | Meaning |
|---|---|---|
| `sitting_date` | date | The sitting. Unique. |
| `printed_label` | str | The index's label for the file, as printed. |
| `printed_parliament` | str | The Parliament the index prints for it, as printed. |
| `file_url` | str | The file's address at Parliament. Where Parliament has moved a file, `scripts/apply_minutes_addresses.py` stores the address that `data/minutes_file_addresses.json` gives. |
| `archive_timestamp` | str | The Internet Archive timestamp of the copy read, where there is one. The Archive files that copy under the address the row held then, which for a row listed in `data/minutes_file_addresses.json` is its `replaced_file_url`. |
| `file_format` | MinutesFileFormat | `PDF` or `WORD`. Postgres type `minutesfileformat`. |
| `sha256` | str | The SHA-256 of the file's bytes. |
| `size_bytes` | int | File size. |
| `file_bytes` | bytes | The file as fetched. Set by the daily step only; `NULL` on a backfill row. |
| `extracted_text` | str | Uncleaned text returned by the extractor. |
| `status_note` | str | Why a file needs review, or another note on the status. |
| `fetched_at` | datetime | When the file was fetched. |
| `status` | MinutesStatus | See above. Postgres type `minutesstatus`. |
| `index_source` | MinutesIndexSource | `LIVE_PAGE`, `ARCHIVE_INDEX_CAPTURE`, or `ARCHIVE_FILE_LISTING`. Postgres type `minutesindexsource`. |
| `index_capture_id` | int | FK → `MinutesIndexCapture.id`, for a row read from a capture. |

### MinutesDivision

One row per division a minutes file prints, from 1 October 2008. Each is paired with the Hansard divisions of its date that have the same Ayes and Noes. `pairing` is one of `PAIRED` (the group has as many Hansard divisions as minutes divisions, and they pair in order), `NO_MATCHING_DIVISION` (no Hansard division has those counts on that date; the row keeps its own minutes-only division), `UNEQUAL_NUMBER` (the two sources hold a different number of divisions with those counts), `TIED` (two reports of the date share a speech number, so the order cannot be trusted) and `ABSTENTIONS_DIFFER` (both print abstentions and they differ). A list whose sides disagree with the printed counts stores no vote rows, and `list_status` says so.

| Field | Type | Meaning |
|---|---|---|
| `ordinal` | int | Order within the file. Unique with `minutes_id`. |
| `printed_counts` | str | Counts as the file prints them. |
| `ayes`, `noes`, `abstentions` | int | The counts. `abstentions` is NULL where none are printed. |
| `printed_list` | str | List as printed, from its heading row to the last line before the text that follows it, without page-header lines. A line that holds a digit or a quotation mark is not part of it. |
| `list_status` | DivisionListStatus | As on `Division`. |
| `pairing` | MinutesDivisionPairing | See above. Postgres type `minutesdivisionpairing`. Set by `services/division_pairing.py`. |
| `minutes_id` | int | FK → `Minutes.id`. |
| `division_id` | int | FK → `Division.id`: the paired Hansard division, or the minutes-only division the row owns. |

### MinutesAttendanceOffice

One row per entry of a minutes attendance list (PRESENT and ABSENT) that prints a title, unique on `minutes_id` and `speaker_id`. `services/minutes_attendance_office.py` reads the entries and matches each to the sitting's attendance rows.

| Field | Type | Meaning |
|---|---|---|
| `office_printed` | str | The title as the entry prints it, without page headers. |
| `entry_line_printed` | str | The entry from the name to the end of its title. |
| `extracted_at` | datetime | When the row was written. |
| `minutes_id` | int | FK → `Minutes.id`. |
| `speaker_id` | int | FK → `Speaker.id`. NULL when no single Member fits. |

### DivisionVote

One row per printed name in a division's list, from the Hansard (`list_source` HANSARD) or the minutes (`MINUTES`). Rows with `vote_choice` ABSENT or PAIRED are stored because the record prints them, and they are not votes. The party breakdown counts only AYE, NO and ABSTAIN. A printed name links to a `Speaker` only by `name_rule` EXACT, INVERTED, BIN_FREE, SAME_WORDS, HAND_LIST, ATTENDANCE_WORDS, or NEAR_MISS, never by prefix or surname; a name that matches no single Member stays with no link. A spelling `PersonNameSpelling` lists for the Member counts as a roster name and takes the same rule value ("Ahmad Khalis Abdul Ghani" links by BIN_FREE). A name that reads as no Member as printed is tried again on the same tiers with Mohd, Muhammad, Muhamad, Mohamad, Mohammed, and Mohammad read as Mohamed on both sides; it takes the rule value of the tier that links it, and a folded name two Members share does not link. ATTENDANCE_WORDS is tried only when the other tiers fail. Its candidates are the Memberships on the attendance rows (present or absent) of that sitting date, less those already linked in the same list, and it links a name of two or more words when exactly one candidate's roster name holds every word, after the lookup-key clean-up below, with a full stop between two words read as a space ("Mohd.Ali"), the spellings of Mohamed read alike, and the titles Haji, Hj, Al-Haj, Mr, Madam and Dato and the word bin left out on both sides (`resolve_by_attendance_words` in `services/speaker_link.py`). Two names in one list that would take the same candidate both stay unlinked, and a Member missing from the printed attendance list cannot be linked this way. NEAR_MISS is tried last, for a misspelt name ("Bryne, K. M.", "Low Par Tuck."). It counts slips on the letters alone (a letter changed, added or dropped, or two neighbours swapped) and links the name to the nearest Member on that attendance list, or on the roster when the sitting has no list. A name printed as one surname, a comma, and then only initials or one given name ("Marhsall, David.") is read in both orders. One slip needs a name of 7 letters, two need 9, and every other candidate must be at least 2 slips further off. Members already linked in the same list are not candidates and do not count as the other Member, so "Lee Choon Mong" (6 November 1956) links to Lim Choon Mong because Lee Choon Eng voted under his own name. Two names that would take one Member both stay unlinked, so does a name within 2 slips of an attendance entry linked to no one, and so does every name after 13 August 2012. A name also stays unlinked when a person who is not on that attendance list, but is on another list of the same Parliament, is as near to it as the Member or nearer, unless the same vote list already links that person (`resolve_by_near_miss` in `services/speaker_link.py`). Before a name is linked, a bracketed note at its end ("Byrne, K. M. (Absent).") is dropped; `printed_name` keeps it. The tiers also try a cleaned lookup key (`get_vote_lookup_keys` in `utils/division_vote_name.py`): a trailing comma, full stop or quote, a printed "(Absent)" and a trailing Madam, Miss, Mdm or Mrs go, "Bani. S. T." reads as "Bani, S. T.", "Jumabhoy,R." gains its space, the full stop after a word of two or more letters goes ("Mohd. Ali bin Alwi"), a glued capital is split ("WongKan Seng"), and a second key joins a run of single letters ("Mohamad Maidin B P M" to "BPM"). The hand list is also read in the natural order of a surname-first name, so "Marshall, D. S." reaches its entry for "d s marshall". Every key must point to the same Member, and the printed form's rule is kept when it links. `party` is the Member's party on the sitting date, and `is_party_uncertain` is true when the party history does not settle it. Spoken corrections to a list are not applied.

| Field | Type | Meaning |
|---|---|---|
| `ordinal` | int | Position in the list. Unique with `division_id` and `list_source`. |
| `printed_name` | str | Name as printed. A name the minutes extraction split across a gap is one name here, and `MinutesDivision.printed_list` keeps the pieces. |
| `vote_choice` | DivisionVoteChoice | `AYE`, `NO`, `ABSTAIN`, `ABSENT`, or `PAIRED`. Postgres type `divisionvotechoice`. |
| `list_source` | DivisionVoteListSource | `MINUTES` or `HANSARD`. Postgres type `divisionvotelistsource`. |
| `name_rule` | DivisionVoteNameRule | The rule that linked the name. NULL when there is no link. Postgres type `divisionvotenamerule`. |
| `party` | str | Party on the sitting date. NULL when there is no link. |
| `is_party_uncertain` | bool | Whether the party on that date is a best reading. |
| `division_id` | int | FK → `Division.id`. |
| `speaker_id` | int | FK → `Speaker.id`. NULL when the name links to no one. |

### DivisionPartyCount

One row per division, side, and party: how many Members of the party stood on that side. It is rebuilt from `DivisionVote` rows and counts only AYE, NO and ABSTAIN. A division is counted from its minutes list when that is stored, and from its Hansard list otherwise; `list_source` says which. `party` is NULL for the Members whose party is not known.

| Field | Type | Meaning |
|---|---|---|
| `member_count` | int | Members of the party on that side. |
| `uncertain_member_count` | int | How many of them have `is_party_uncertain` set. |
| `party` | str | The party. NULL when none is known. |
| `list_source` | DivisionVoteListSource | The list the rows came from. |
| `vote_choice` | DivisionVoteChoice | `AYE`, `NO`, or `ABSTAIN`. A check constraint refuses any other. |
| `division_id` | int | FK → `Division.id`. Unique with `vote_choice` and `party`. NULLs are not distinct in that uniqueness rule. |

### RecordedDissent

One row per printed list of Members who had their dissent or abstention recorded on a question decided on the voices, with no division. A recorded dissent is not a division and is never counted as one: it has no Ayes, no Noes and no count line, and it names only the Members who rose, so a Member it leaves out may have been away. It shows that a dissent was recorded on a date, never that anyone voted Aye. The rows come from a Hansard line that names the Members who rose, printed as a procedural row ("Hon Members Mr Pritam Singh, ... rose for their dissent to be recorded.") or in brackets as a chamber event ("[_Hon. Member Mr Low Thia Khiang stood up to indicate his dissent._]"), or, with `source` MINUTES, from a minutes list no Hansard line pairs with. The first named line is on 18 October 2010, and most are from 18 August 2015. A line that names no one ("Hon Members indicated dissent.") is the House answering on the voices, not a recorded dissent, and is not stored. A minutes-only row has no speech row and no `report_dissent_number`, and its question stays NOT_READ; its minutes row holds the question the minutes print. Its report comes from the minutes. When the Chair takes one list again to add a Member, with only talk between the two lists, the later list is the row and the earlier one is not stored (6 February 2017, `bill-282#`, third reading). Before 18 August 2015 the Hansard mostly prints single requests in free wording ("please record my 'nay'"), which no rule reads; see [coverage-gaps.md](coverage-gaps.md).

| Field | Type | Meaning |
|---|---|---|
| `sitting_date` | date | The sitting. |
| `parliament_number` | int | The Parliament of that sitting. |
| `report_dissent_number` | int | The line's number within its report, in speech order. Unique with `sprs_report_id`. NULL for a minutes-only row. |
| `speech_ordinal` | int | The `speech.ordinal` of the row that prints the names. NULL for a minutes-only row. |
| `source` | RecordedDissentSource | `HANSARD` for a row read from a Hansard line, `MINUTES` for a list only the minutes show. Postgres type `recordeddissentsource`. |
| `choice` | RecordedDissentChoice | `DISSENT` or `ABSTENTION`, as the line or list prints it ("for their dissent to be recorded", "to indicate their abstention"; "dissenting", "abstaining"). When the line prints only who rose ("raised their hands"), the choice comes from the nearest of the 3 rows above it that names one, which is the Chair's request ("who wants to have their dissent recorded", "who is abstaining", "their objection to clause 5 recorded"); a line with neither is not stored. Postgres type `recordeddissentchoice`. |
| `list_status` | DivisionListStatus | `STORED` for every Hansard row, since a line that names no one is not stored, and `NOT_PRINTED` for every minutes-only row. Postgres type `divisionliststatus`. |
| `printed_list` | str | The Hansard line as printed. NULL for a minutes-only row. |
| `question_text`, `question_speech_ordinal`, `question_source`, `question_referred_text`, `question_referred_speech_ordinal` | | As on `Division`, read by `get_recorded_dissent_question` in `services/division_question.py`, which differs from the division reader in four ways. A question decided on the voices ("Question put, and agreed to.") is the question a dissent was recorded on, so the reader takes it instead of stopping at it. A procedural row that opens "The question, "That ..."" or "The original motion as amended, ... put" also counts as a put line. The reader looks back from the names row to the previous dissent line or division count row of the report, over at most 25 speech rows, and passes the voices ("Hon Members: Aye.", "Some hon Members said "Aye"") and a printed result of the question ("Resolved, ...", "Bill accordingly read a Second time"). It stops at any other procedural row ("Clause 13 ordered to stand part of the Bill.", "Bill considered in Committee") unless that row is part of a motion printed under its put line, so a line recorded after a later step reads NOT_READ rather than an earlier question. |
| `sprs_report_id` | str | FK → `Report.report_id`. For a minutes-only row, the report of that date whose title opens the nearest item heading above the decision, read by `services/minutes_dissent_report.py`. When several reports carry the title, because the debate stopped for a break or took two motions together, it is the last one printed. NULL when no report fits, or when the choice between two rests on a printed place that is missing. |

### MinutesRecordedDissent

One row per list a minutes file prints under "with the following Members dissenting" or "abstaining" (from 14 July 2015), or under "with Mr ... (Nominated Member) dissenting" in the older wording (2007 to 2010). One sentence that prints both ("with the following 3 Members dissenting and 9 Members abstaining", 8 May 2019) gives two rows. Each row is paired with the Hansard rows of its date that have the same `choice`. `pairing` is one of `PAIRED` (the date has as many Hansard rows as minutes rows with that choice, and they pair in order; or the two sources hold a different number and the row's question matches exactly one Hansard row that matches no other minutes row. A question matches when the minutes `question_text` is inside the Hansard `question_text` or `question_referred_text`, or the minutes `printed_decision` equals the Hansard `question_text`, ignoring case, spacing and end punctuation; a bare "Question put, and agreed to" names no question and never matches. Names are never compared), `NO_MATCHING_DISSENT` (the Hansard of that date prints none with that choice; the row owns a minutes-only `RecordedDissent`), `UNEQUAL_NUMBER` (the two sources hold a different number and the row's question matches no single Hansard row; the row owns a minutes-only `RecordedDissent`) and `TIED` (two reports of the date share a speech number, so the order cannot be trusted; the row owns a minutes-only `RecordedDissent`).

| Field | Type | Meaning |
|---|---|---|
| `ordinal` | int | Order within the file. Unique with `minutes_id`. |
| `choice` | RecordedDissentChoice | `DISSENT` for "dissenting", `ABSTENTION` for "abstaining". |
| `printed_decision` | str | The words that decide the question, from the start of their sentence to "with": "Question put, and agreed to", "Clause 13 agreed to", "Question, "That amendment number (2) be made.", put, and agreed to". The sentence starts after the last blank line, the last line that ends in a full stop or the end of the list before it, at most 4 lines back, so it can hold the numbered item's heading ("8 Securing Singaporeans' Jobs and Livelihoods – (Minister for Finance) – Question on original motion, put and agreed to"). Runs of spaces and line breaks read as one space. |
| `question_text` | str | The quoted question the decision is on, read from the decision itself or, when it quotes none, from the last "Question ..., "That ..."" before it in the same numbered item with no decision between them. Without its quotation marks. NULL when the minutes quote none there ("Clause 13 agreed to"). |
| `printed_count` | int | The number of Members the sentence prints for this list ("the following 3 Members"). NULL when it prints none. |
| `printed_list` | str | The decision sentence and the names as printed, from the start of the decision to the last name, without page-header lines. |
| `list_status` | DivisionListStatus | `STORED` when the names were read and match `printed_count` where one is printed, `COUNTS_DISAGREE` when they do not (no member rows), `LAYOUT_UNREADABLE` when no entry follows the sentence, an entry has no closing bracket, the two columns of a two-list sentence cannot be told apart, or a titled name with no bracket follows the list (no member rows). A list ends at the first line that is not an entry with a bracket, at the next numbered item, or before a bracket the next line does not close. |
| `pairing` | MinutesRecordedDissentPairing | See above. Postgres type `minutesrecordeddissentpairing`. Set by `services/recorded_dissent_pairing.py`. |
| `minutes_id` | int | FK → `Minutes.id`. |
| `recorded_dissent_id` | int | FK → `RecordedDissent.id`: the paired Hansard row, or the minutes-only row this row owns. |

### RecordedDissentMember

One row per Member a recorded dissent list names, from the Hansard line (`list_source` HANSARD) or the minutes list (`MINUTES`). A name links to a `Speaker` by the rules `DivisionVote` uses (`name_rule` EXACT, INVERTED, BIN_FREE, SAME_WORDS, HAND_LIST, ATTENDANCE_WORDS, or NEAR_MISS), never by prefix or surname, and a name that matches no single Member stays with no link. The title ("Mr", "Ms", "Assoc Prof", "Dr") and the bracketed constituency or seat at the end of a minutes entry ("(Aljunied)", "(Nominated Member)", "(Member for Hougang)") are dropped before a name is linked, as `DivisionVote` drops a bracketed note, because the lists print every name with its title and the vote rules match names without one; `printed_name` keeps both. The row holds no party: nothing counts a dissent list by party, and the party of a linked Member is on `Speaker` and `PartyAffiliation`.

| Field | Type | Meaning |
|---|---|---|
| `ordinal` | int | Position in the list. Unique with `recorded_dissent_id` and `list_source`. |
| `printed_name` | str | The entry as printed, title and bracket included ("Ms Sylvia Lim (Aljunied)"). An entry the minutes break across two lines is one entry here, joined with one space. |
| `list_source` | RecordedDissentSource | `HANSARD` or `MINUTES`. |
| `name_rule` | DivisionVoteNameRule | The rule that linked the name. NULL when there is no link. |
| `recorded_dissent_id` | int | FK → `RecordedDissent.id`. |
| `speaker_id` | int | FK → `Speaker.id`. NULL when the name links to no one. |

### PutForward

One row for each Member credited with putting something forward in Parliament, unique on `sprs_report_id`, `kind`, `role`, `ordinal`, and `printed_name`. The site counts only within one Member, so the table holds no ranking and no comparison. A Bill's presenter, the mover of a motion, the Member who raised an adjournment matter and the Member who presented a petition each get a row. A row credits a Member with moving or presenting, never with the Member's view. The first rows are from 1955.

| Field | Type | Meaning |
|---|---|---|
| `kind` | PutForwardKind | `BILL`, `MOTION`, `ADJOURNMENT_MATTER` (a matter raised on the adjournment, including a report typed motion that follows its sitting's ADJOURNMENT MOTION report), `LEAVE_MOTION` (a private Member's leave to introduce a Bill, stored only where the report has no first reading line), or `PETITION`. Postgres type `putforwardkind`. |
| `role` | PutForwardRole | `MOVER` (the credited Member), `ALSO_NAMED` (a Member whose name the motion also stood in, from its footnote, never the mover), `STAND_IN` (the Member who presented a Bill or moved a motion for a Minister, whose office is the `MOVER`), or `SECOND_READING_MOVER` (the Member who moved the Bill's first second reading). Postgres type `putforwardrole`. |
| `rule` | PutForwardRule | How the Member was found: `PRINTED_NAME` (the first reading line names the Member), `OFFICE_ON_DATE` (the printed office, resolved to its holder on the sitting's date, or to the one Member whose exact title on that sitting's attendance list is the printed one), `SPEECH_LINK` (the speech row that makes the move), `FOOTNOTE` (the motion's "also stood in the name" line), or `HAND_KEPT` (`data/hand_kept_put_forward.json`: a petition's prayer, or a misprinted name or office linked by hand). Postgres type `putforwardrule`. |
| `printed_name` | str | The words the record prints for the Member or office. May be empty when the paragraph has no label. |
| `on_behalf_of` | str | The words that say for whom the Member acted, as printed ("the hon Member Mr Yeo Guat Kwang"). NULL when the record prints none. |
| `extract` | str | For `HAND_KEPT` rows, up to 14 words copied unbroken from the paragraph at `ordinal`: what a petition asked for, or the words in which a motion is moved. NULL otherwise. |
| `ordinal` | int | The `speech.ordinal` of the row the credit was read from. |
| `sprs_report_id` | str | Indexed FK → `Report.report_id`. |
| `speaker_id` | int | Indexed FK → `Speaker.id`. NULL when no single Member could be named: an office with no holder on the date or with two, a title the attendance list prints differently, or a printed name no registry entry matches. |

### Amendment

One row for each change a Member put to a Bill or a motion, unique on `sprs_report_id`, `ordinal`, and `change_number`. A change is one instruction the record prints ("In page 3, line 4, to leave out ..."), so one move can hold several rows. A clause voted out of a Bill is a change with no mover. A change printed at two sittings has one row, in the report that decides it. The first rows are from 1955.

| Field | Type | Meaning |
|---|---|---|
| `target` | AmendmentTarget | What the change is to: `BILL` or `MOTION`. Postgres type `amendmenttarget`. |
| `target_motion` | str | The words that name the Bill's own motion, such as one to put off its second reading, for an amendment to it. NULL otherwise. |
| `ordinal` | int | The `speech.ordinal` of the row in which the Member moved it, or of the row that prints the change where the record prints no move. |
| `change_number` | int | The change's place among those of one report and `ordinal`, from 1. |
| `printed_text` | str | The opening words of the change, as printed. NULL where the record does not print the change. |
| `outcome` | AmendmentOutcome | `AGREED`, `NEGATIVED`, `WITHDRAWN`, `CANNOT_BE_MOVED` (the Chair did not allow it), `NOT_MOVED` (given notice of and never moved), or `NO_DECISION` (the record prints no decision). NULL where the nightly rule could not tell which amendment a decision was on; an alert names the report. Postgres type `amendmentoutcome`. |
| `outcome_text` | str | The words the outcome was read from, as printed. NULL with `NO_DECISION` or no `outcome`. |
| `outcome_ordinal`, `outcome_sprs_report_id` | int, str | The paragraph and report that print the outcome, which may be a later sitting's. |
| `implied_outcome`, `implied_outcome_text`, `implied_outcome_ordinal` | AmendmentOutcome, str, int | Set only with `NO_DECISION`, where a later line of the report says the clause or the Bill stands "as amended": the outcome that line implies, its words and its paragraph. |
| `motion_ordinal`, `motion_sprs_report_id` | int, str | The `ordinal` and report of the motion's `put_forward` row, for an amendment to a motion that has one. |
| `printed_name` | str | The words the record prints for the mover. NULL for a clause voted out. |
| `rule` | PutForwardRule | How the mover was found, as in `put_forward`. |
| `on_behalf_of` | str | The Member or Minister the amendment stood in the name of, as printed, where another Member moved it. |
| `sprs_report_id` | str | FK → `Report.report_id`. |
| `speaker_id` | int | Indexed FK → `Speaker.id`. NULL where the record names no mover. |
| `amends_id` | int | Indexed FK → `Amendment.id`. The amendment this one amends, for an amendment to an amendment. |

### AmendmentPerson

One row for each further Member tied to an amendment, unique on `amendment_id`, `role`, and `printed_name`: `STAND_IN` (the Member who moved it for a Minister) or `ALSO_NAMED` (a Member whose name it also stood in). `rule`, `printed_name` and `speaker_id` mean what they mean in `put_forward`.

### MotionResult

One row for each motion or motion for leave with a printed result, unique on `sprs_report_id` and `ordinal`, which are those of the motion's `put_forward` row.

| Field | Type | Meaning |
|---|---|---|
| `result` | MotionResultKind | `AGREED`, `AGREED_AS_AMENDED`, `NEGATIVED`, `WITHDRAWN`, `RESOLVED` (the record prints only the resolution), `LAPSED`, `REFERRED` (sent to a Select Committee), or `NOT_MOVED` (filed and never moved). Postgres type `motionresultkind`. |
| `result_text` | str | The words the result was read from, as printed. |
| `result_ordinal`, `result_sprs_report_id` | int, str | The paragraph and report that print the result, which may be a later sitting's. |

### BudgetReport

One row for each report of a Budget that a year's page lists, unique on `sprs_report_id`. It holds the `budget` reports of a main Budget whose title says what they are, and the readings of each main Supply Bill. A report of a supplementary vote has no row, and neither does a progress report, an appendix, or a report whose title gives no kind.

| Field | Type | Meaning |
|---|---|---|
| `financial_year` | int | The year the financial year starts in: the Budget of 2026 is 2026. It is the year the report prints, else the one year the other reports of its sitting day print, else the sitting date, counting October onward as the next year. |
| `kind` | BudgetReportKind | `STATEMENT` (the Budget statement), `STATEMENT_DEBATE` (the debate on it), `HEAD_DEBATE` (the Committee of Supply on one head, including a report under a general Estimates title whose lines all vote that one head), `HEADS_TOGETHER` (several heads in one report), `ESTIMATES` (totals, resolutions and votes on account), or `SUPPLY_BILL` (a reading of the main Supply Bill). Postgres type `budgetreportkind`. |
| `body_printed` | str | The ministry or department as the title or subtitle prints it, without "BUDGET, " or brackets. NULL when neither names one. |
| `head_code` | str | For `HEAD_DEBATE`, the number or letter of the head debated, a leading D dropped: from the title, else the opening heading of a report that prints no other head's heading or whose first head vote is for that head, else the heading and cut motions, else the only head voted. The backfill also takes the one number another report of the year prints for the same body. NULL when none of these gives one head. |
| `is_on_account` | bool | The report takes a vote on account, or is of a sitting day that did and prints no Development head's heading. It has no `head_code`, and its only lines are totals. |
| `period_printed` | str | On an `ESTIMATES` report, the first period one of its speech rows prints in the form "1st April, 2006 to 31st March, 2007", as printed. NULL on every other kind, and where none prints it. |
| `sprs_report_id` | str | Unique FK → `Report.report_id`. |

### BudgetLine

One row for each head vote, each head listed in a block vote, and each printing of a total in a report of a main Budget, and one for each head vote that a reading of a main Supply Bill prints, unique on `sprs_report_id`, `ordinal`, and `position`. Figures are stored as printed and never added up.

| Field | Type | Meaning |
|---|---|---|
| `ordinal` | int | The `speech.ordinal` of the row the line was read from. For a list of heads, the row that prints the numbers. |
| `position` | int | The line's place among the lines of that paragraph, from 0, because one paragraph can list many heads. |
| `kind` | BudgetLineKind | `HEAD_VOTE` (a sum voted for one head, including a sum printed beside its head in a list or table), `HEAD_IN_BLOCK` (a head listed among heads voted together, with no figure of its own; a range such as "14 to 18 inclusive" has a row for each number), or `TOTAL` (the whole sum of an Estimates, with a row each time it is printed, so a total printed when the question is put and again when the resolution is reported has two). A head that the record lists and then votes with its sum has a row of each kind, as Development heads H and I of FY1977 do. Postgres type `budgetlinekind`. |
| `side` | BudgetSide | `MAIN` or `DEVELOPMENT`. NULL when the record names neither, as most main votes of 1965 to 1972 do. Postgres type `budgetside`. |
| `head_printed` | str | The head's number or letter as printed ("V", "0601", "D 43", "0"). For a printed range, the words that print it ("14 to 18 inclusive"), the same on the row for each number in the range. NULL for a total, and for a head vote whose line prints no number. |
| `head_code` | str | `head_printed` without a leading D. On a row of a printed range, that row's own number. Where the printed number cannot be one, or a report votes one head that is not the one it debates, the report's own `head_code`, which may be NULL. A head vote whose line prints no number has the report's own `head_code`, and is stored only where the report debates that one head. |
| `amount_printed` | str | The figure's characters as printed, never converted ("$158,962,520,000"). NULL for `HEAD_IN_BLOCK`. |
| `flag` | BudgetLineFlag | Why the figure or head number is doubtful: `NO_FIGURE_PRINTED`, `NO_DOLLAR_SIGN`, `DOUBLED_DOLLAR_SIGN`, `FIGURE_MISPRINTED`, `HEAD_NUMBER_MISPRINTED`, or `WRONG_HEAD`. Postgres type `budgetlineflag`. |
| `paper_printed` | str | On a total, the Command paper as printed ("Cmd 4 of 2026"). |
| `period_printed` | str | On a total, the period as printed ("1 April 2026 to 31 March 2027"), or "1994/1995" where the total prints "FY 1994/1995". |
| `wording_printed` | str | On a total, "on account" or "to complete the sum necessary" where the record says so. |
| `sprs_report_id` | str | FK → `Report.report_id`. |

### report_search

A materialized view with one row per report, whether or not the report has text. It has no SQLModel class. Migration `d4a91c7e5b28` builds it from `report.title_tsv` and the stored paragraph vectors in `speech.transcript_tsv`, never from the text, so it can never stem or split a word differently from paragraph search. Step 26 of the daily refresh rebuilds it with `REFRESH MATERIALIZED VIEW CONCURRENTLY`, so a supervised write to speech text or a title reaches it by the next run. The view includes reports on the takedown list, and the API leaves those out of every search. `rebuild.sh` refreshes it in its last step. See [refresh.md](refresh.md) and the data loss register row for the position cap.

| Field | Type | Meaning |
|---|---|---|
| `report_id` | int | `Report.id`. Unique, so the view can refresh concurrently. |
| `search_tsv` | tsvector | The report's title vector at weight `A`, joined to its paragraph vectors in `speech.ordinal` order at weight `D`. A report with no title vector or no speech rows gets an empty vector for that part. Postgres keeps no word position past 16,383 and at most 256 positions per word, so a position past 16,383 counts as 16,383. GIN index. |
| `character_count` | bigint | The sum of `char_length(speech.transcript)` over the report's speech rows, 0 for a report with none. The API reads it as the report's length. |

### report_search_fact

A materialized view with one row per report that `report_search` holds and `report` still has. It has no SQLModel class. Migration `a7c3e5f1b92d` builds it from `report_search` and `report`, and migration `b6e1d9a4c0f2` adds `parliament_number` and `report_type`. The API's report search joins the word rows to it, so it reads one narrow row per report instead of probing `report_search` and `report` once for each report that holds a word, and it takes the report count and the mean length from it. A search under a Parliament, date, report type, Ministry, Act, asked-by or takedown filter cuts the report ids on this view before it ranks them. Step 26 of the daily refresh refreshes it concurrently after `report_search` and before `report_search_word`, and a supervised write refreshes all four views after its last commit. A report's title, date or length changes here only at a refresh, and a report deleted since the last refresh stays until the next one.

| Field | Type | Meaning |
|---|---|---|
| `report_id` | int | `Report.id`. Unique, so the view can refresh concurrently. |
| `character_count` | bigint | `report_search.character_count`, the report's length. |
| `sitting_date` | timestamp | `Report.sitting_date`. |
| `title` | varchar | `Report.title`, which the ranking checks for a quoted phrase. |
| `title_tsv` | tsvector | `Report.title_tsv`, which the ranking checks for a title match. |
| `parliament_number` | int | `Report.parliament_number`, which the Parliament filter reads. |
| `report_type` | varchar | `Report.report_type`, which the report type filter reads. |

### report_search_word

A materialized view with one row per word that `report_search.search_tsv` holds, built by unnesting that column. It has no SQLModel class. Migration `d4a91c7e5b28` added it, and migration `f8a4c2e19b37` widened it with `report_ids` and `mention_counts` and replaced `ts_stat` with a direct read of `report_search`, so `pg_dump` sees the dependency directly. The API reads it for candidate reports, mention counts, and the rarity of each typed word. Step 26 of the daily refresh refreshes it concurrently right after `report_search`.

| Field | Type | Meaning |
|---|---|---|
| `lexeme` | text | A stemmed word as the `english` search configuration stores it. Unique. |
| `report_count` | int | How many reports' `search_tsv` hold the word, counted once per report. |
| `report_ids` | int[] | Ascending `Report.id` values whose `search_tsv` holds the word. |
| `mention_counts` | smallint[] | For each report in `report_ids` at the same index, the number of stored positions in `search_tsv` for the word (1 to 256). |

### report_search_word_mask

A table the nightly refresh rebuilds, one row per lexeme that 3,000 reports or more hold, with the bit masks the API's quoted-phrase search uses to drop reports before it reads their paragraphs. Migration `d7e2a9c4f1b6` creates it empty and `populate/report_search_masks.py` fills it after the report search views, from `report.title` and every `speech.transcript`. Text is lowercased and cut at every run of characters that are not letters or digits, as Postgres's `[^[:alnum:]]+` cuts it, and each paragraph and the title is its own segment. For each word whose English stem is the row's lexeme, `left` takes two bits for the two-word and the three-word group that ends in the word, and `right` the same for the groups that start with it. A group's two bits are the first two bytes of the md5 of its words joined by a space, each taken modulo 128. `utils/phrase_masks.py` holds the formula and the API repeats it, so `tests/test_phrase_masks.py` and the API's test hold the same values.

| Field | Type | Meaning |
|---|---|---|
| `lexeme` | text | A stemmed word as the `english` search configuration stores it. Primary key. A lexeme under the floor has no row, or a row with empty arrays after it fell below. |
| `report_ids` | int[] | `Report.id` values that hold the lexeme, ascending. |
| `left_low`, `left_high` | bigint[] | For each report in `report_ids` at the same index, the low and the high 64 bits of its 128-bit left mask, as signed numbers. |
| `right_low`, `right_high` | bigint[] | The same for the right mask. |

The table has a SQLModel class (`database/report_search_word_mask.py`) and a loss: a phrase's report is kept whenever its row or its entry is missing, so the masks can only drop a report that cannot hold the phrase. A report whose text changed since the last build can hold bits that are out of date until the next refresh. Nothing is cleaned or hidden here, so the table adds no row to the data loss register.

### report_search_wildcard_word

A materialized view with one row per word that appears in a report's paragraphs or title, split at every character that is not a letter or digit and lowercased, and left out when the `english` search configuration would read it as a stop word. It has no SQLModel class. Migration `b3d7e1f90a26` builds it from `speech.transcript` and `report.title` of every report in `report_search`, so a wildcard search finds a word by its letters as the paragraph check does, which the stemmed `report_search_word` cannot. Step 26 of the daily refresh refreshes it concurrently after `report_search_word`.

| Field | Type | Meaning |
|---|---|---|
| `word` | text, collation `C` | The word, lowercased. Unique. |
| `clean_ids` | int[] | Ascending `Report.id` values where the word has a position with a space, comma, semicolon, bracket, quote, `$`, `%` or sentence end on both sides. Null for a word that is not 1 to 20 characters of `a` to `z` and `0` to `9`, and when no report holds it clean. |
| `other_ids` | int[] | Ascending `Report.id` values where the word stands only beside a hyphen, an apostrophe, a slash or another mark. A word that is not 1 to 20 characters of `a` to `z` and `0` to `9` lists every report here. Null when it has none. |


---

## Report types

`Report.report_type` identifies the kind of parliamentary business.

| `report_type` | What it contains |
|---|---|
| `oral-answer` | A question asked in the chamber and answered verbally by a minister. The most common type. |
| `written-answer` | A question filed for written answer, with the written reply. SPRS calls the section "Written Answers to Questions". Before 22 December 1981 it also holds 21 oral questions of 1957 to 1969 that were answered in writing, because Question Time ran out or the minister or the member was absent. 19 of them open "The following Question for Oral Answer stood on the Order Paper"; the other two sit under such an opening in another report of 7 June 1963. |
| `written-answer-na` | A question filed for oral answer that Question Time did not reach, so the minister's reply is printed in writing. SPRS calls the section "Written Answers to Questions for Oral Answer not Answered by End of Question Time". Older-system headers print "Oral Answers to Questions Not Reached" from December 1981 to February 2011 and "... for Oral Answer not Answered by 3.00 pm" (5.00 pm on 14 May 2012) from October 2011. The type starts on 22 December 1981. |
| `clarification` | A clarification spoken in the chamber. Most are an office holder correcting or adding to something said earlier, by them or by a member, in the same sitting or a later one. Of the 54 stored, 4 are members clarifying their own words, 2 are points of order and 1 is the Government Whip on the speaking order. The type starts on 21 November 2011. |
| `motion` | A formal motion debated in the chamber, including adjournment motions. |
| `matter-adj` | An adjournment matter raised at the end of a sitting. |
| `bill` | A bill reading (first, second, or third). Procedural readings are often single-line entries with no speeches. |
| `bill-intro` | A bill introduction notice. No speeches. |
| `ministerial-statement` | A statement delivered by a minister, not in response to a question. |
| `written-statement` | A written correction of an office holder's earlier words, circulated with the leave of the Speaker or Deputy Speaker under Standing Order 29(5). SPRS calls the section "Corrections by Written Statements". Every title reads "Clarification by ...", the same form most `clarification` titles take, so only the type tells a written correction from a spoken one. The type starts on 7 October 2019. |
| `budget` | Budget debates and Committee of Supply proceedings. Also covers procedural budget orders, which have no speeches. |
| `speaker` | Statements or rulings from the Speaker of the House. |
| `deputy-speaker` | Statements from the Deputy Speaker. |
| `personal-explanation` | A personal explanation by an MP. |
| `point-of-order` | A point of order raised during proceedings. |
| `tribute` | A tribute paid to a member or public figure. |
| `president-address` | The President's address to Parliament, and addenda from ministers. |
| `petition` | A petition presented to Parliament. |
| `admin-oaths` | Administration of oaths of office. |
| `obituary-speech` | Obituary speeches for deceased members or public figures. |
| `yang-di-message` | A message from the Yang di-Pertuan Negara (head of state in the colonial/early independence period). |
| `misc` | Miscellaneous parliamentary records that do not fit other categories. |
| `atbp` | Assent to Bills Passed, the formal record of presidential assent. No speeches. |

SPRS types 39 reports `oral-answer` that hold no spoken exchange, only a numbered question and its written reply: 29 of 1 June 1998 and 5 of 16 October and 10 November 2003 whose header reads "Oral Answers to Questions Not Reached", and 5 of 16 October 2003 headed "Written Answers to Questions". On 10 November 2003 the question "Internet Chatrooms" is stored twice, and the types are swapped: the written reply (24876) is `oral-answer` and the spoken exchange (24867) is `written-answer-na`. The pipeline keeps SPRS's types, so the data loss register has no row for them. A change that reclassifies them adds one.

---

## Key identifiers

Four identifiers locate records and connect them across tables.

**Parliament number** identifies the parliament session. Parliament 0 is the colonial Legislative Assembly (1955 to 1965). Numbers increment from 1 at independence.

**Volume number**: Hansard volumes span multiple sessions and are the primary archival unit. They do not reset at each parliament.

**Sitting date**: the natural key for joining `Report` to `Sitting`. A sitting date maps to exactly one `Sitting` row and many `Report` rows.

**Report ID**: the SPRS identifier for an individual item. Stable across pipeline re-runs.

---

## Known limitations

Seven limits affect coverage, text, speaker links, and vote lists.

- Records from 1955 to 1965 cover the colonial Legislative Assembly and the State of Singapore, not the Republic of Singapore Parliament. `Speaker.is_legislative_assembly = True` marks these members.
- Every record with text has speech rows (counted on 19 October 2026).
- 132 of 46,649 records have no text, counted on 19 October 2026: 122 with `content` `NULL`, 114 of them `atbp` records whose newer-system bill list is in `sitting.a2b`, and 10 with an empty `content`. 121 of the 132 are newer-system records.
- Some raw titles hold Windows-1252 mojibake (e.g. `â€™` instead of `’`). `Report.title` and `Report.subtitle` hold none (counted on 19 October 2026). 11 `Report.original_title` values keep it: the 7 `budget` and 4 `president-address` titles that the title fix rewrote. The raw title is in `hansardwebsiteresponse.title`.
- `Speech.speaker_id` is incomplete for colonial-era and early-parliament records.
- Hansard name lists are read by position from `report.content`: a column of a `<pre>` list is a strip that stays blank on every name line (see `docs/data-loss-register.md`). Lists printed as `<pre>` blocks, as tables and as one name per paragraph are read. A spoken total reads the list printed before it (see `docs/parsing.md`). A list printed as an image, a bare heading with no names and any other shape stay unread (`LAYOUT_UNREADABLE` or `NOT_PRINTED`). A list whose names do not add up to its printed counts (15 May 1985: 55 names against 56 printed) stores its counts and `printed_list` and no names.
- ~3% of modern-era sitting documents have a missing space before the time (e.g. `"The House met at3.00 pm"`). This is a defect in the raw HTML.

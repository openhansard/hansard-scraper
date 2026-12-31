# SPRS for Hansard tools

This guide covers requests, response formats, and source gaps in the Singapore Parliament Reports System (SPRS) for developers building their own Hansard tools. A report is one item of business, such as a question, a bill, or a motion. A sitting is the day's proceedings and can contain many reports.

The project's database is not published. [Setup](../README.md#setup) covers building a copy with the scraper; steps 1 to 4 fill 10 of the database's 55 tables for the dates crawled. Clause 6 of Parliament's [terms of use](https://www.parliament.gov.sg/terms-of-use) states: "Except as otherwise provided, the Contents of this Site shall not be reproduced, republished, uploaded, posted, transmitted or otherwise distributed in any way, without the prior permission of Parliament of Singapore."

## Endpoints and request methods

The scraper uses five undocumented SPRS endpoints. Four take a POST with a JSON body; the file download takes a GET. All paths below start at `https://sprs.parl.gov.sg`.

| Purpose | Method | Path | Body |
|---|---|---|---|
| Report search | POST | `/search/searchResult` | Search form below |
| Report text | POST | `/search/getHansardTopic` | `{"id":"<id>"}` |
| Sitting | POST | `/search/getHansardReport/` | `{"sittingDate":"DD-MM-YYYY"}` |
| Attached file | GET | `/search/search/download?value=<download_value>` | None |
| Select Committee on Bills reports | POST | `/selectcommittee/search` | [Committee search form](#committee-reports) |

The sitting path ends with a slash, and the download path repeats `search/search`. A GET to the search endpoint returned HTTP 500, not 405. The status alone cannot distinguish a wrong method from a [date with no sitting](#sitting-responses).

## Report search and sitting dates

The scraper searches for reports one calendar month at a time, then collects distinct `sittingDate` values. SPRS has no endpoint that lists sittings.

This request fetches the first page for one sitting. The user agent's contact is a placeholder for the builder's email address or web page. The scraper's [crawl pace](#crawl-pace-and-firewall-challenges) applies to repeated requests.

```bash
curl 'https://sprs.parl.gov.sg/search/searchResult' \
  -H 'User-Agent: my-hansard-tool (+you@example.com)' \
  -H 'Content-Type: application/json' \
  --data '{
    "keyword":"undefined",
    "fromday":"14", "frommonth":"11", "fromyear":"2012",
    "today":"14", "tomonth":"11", "toyear":"2012",
    "dateRange":"custom", "reportContent":"with all the words",
    "parliamentNo":"", "selectedSort":"date_dt desc",
    "portfolio":[], "mpName":"", "rsSelected":"", "lang":"",
    "startIndex":"0", "endIndex":"19",
    "titleChecked":"false", "footNoteChecked":"false",
    "ministrySelected":[]
  }'
```

The form uses the literal string `"undefined"`. Its values are strings except for the empty lists. A page holds 20 hits; `startIndex` advances by 20, and `endIndex` is `startIndex + 19`.

The response is a JSON list. The first hit's `maxResult` is a string containing the total, `"50"` for this example. The fields `reportId`, `reportVersion`, `htmlFileName`, and `sittingDate` supply the next requests. Hits also carry titles, report types, Parliament and volume numbers, and column fields. [The search schema](../schemas/hansard_search_result.py) lists them.

Search dates can be unpadded, such as `10-9-2012`. The scraper converts them to `DD-MM-YYYY` for sitting requests.

A search with no hits can return HTTP 500 with `{"errorCode":0,"description":"No Results Found"}`. The scraper treats that body as an empty result without retrying; it also accepts HTTP 400 with that text. A 200 answer whose JSON is not a list is an empty result only when it holds "No Results Found". Any other such answer is a failed request, which the scraper retries and then raises.

An empty list does not prove that nothing was published, so each [daily refresh](refresh.md#what-a-run-does) first searches a sitting date whose reports are already stored.

### Pagination and distinct ids

The scraper deduplicates hits by `reportId`, because equal sort keys can return in a different order on each request. One pass can repeat hits and miss others. [The search gateway](../gateway/hansard_search.py) re-requests every page until the distinct ids reach `maxResult`, up to 25 passes.

The total can remain out of reach. [Coverage gaps](coverage-gaps.md) records six hits in three windows that the search counts but never returns, checked on 17 October 2026. The scraper logs the shortfall when it stops. Search rank differs from [printed order](#sections-and-printed-order).

## Report responses across the system split

The older system (`sprs2`) serves sittings before 10 September 2012; the newer system (`sprs3`) serves sittings from that date. Parliament 12 spans both, so Parliament number cannot determine the format. Six differences affect fetching and parsing:

| Field or behaviour | Older system | Newer system |
|---|---|---|
| Hit's `reportVersion` | `sprs2` | `sprs3` |
| Topic request's `id` | `htmlFileName`, falling back to `reportId` | `reportId` without its trailing `#` |
| Topic text | `htmlContent` | `resultHTML.content` |
| Sitting body | Flat, with `htmlFullContent` | Nested, with `metadata` and no full-sitting HTML |
| Attendance source | PRESENT and ABSENT in sitting HTML | `attendanceList` |
| Debate sections | No section list | `takesSectionVOList` |

For example, the topic request takes `{"id":"019_20111122_S0015_T0002"}` for an older report, or `{"id":"written-answer-1125"}` for a newer one. Both text fields contain HTML. An error response instead holds `errorCode` and `description`.

Newer Assent to Bills Passed reports, whose type is `atbp`, record the President's assent to bills. They return `resultHTML: null`; the bill list appears in `resultData.atbpList` or the sitting's `a2bList`. Other empty text responses can be source failures. [The data dictionary](data-dictionary.md) gives counts and exceptions.

The newer topic response carries footnote text in `resultHTML.footNote`, which the scraper does not store; its saved HTML retains the markers. [The raw mapping](adr/0003-newer-system-raw-mapping.md) describes that loss. [Parsing internals](parsing.md) covers the differing HTML layouts and text defects.

Parliament edits published reports, so [the recheck job](refresh.md#the-recheck-job) refetches stored reports to check for changes.

## Report ids

The scraper stores report ids as strings. A newer id combines a type, a number, and a trailing `#`, such as `written-answer-na-1105#`. The number belongs to the type and is not unique on its own.

Older ids are long strings with internal `#` characters, such as `00076215-WA.00077517-WA_3#hansardContent43a675dd-5000-42da-9fd5-40978d79310f#`. Their file stems contain the sitting date as `YYYYMMDD`. The [topic mapping](#report-responses-across-the-system-split) determines which string the request takes.

Two older hits can name the same file under different report ids and carry identical text. [The excluded-id file](../data/excluded_report_ids.json) records which copy the scraper keeps and why. Reports join to sittings by sitting date.

### Delisted and renamed ids

SPRS can drop an id or change its type prefix, while the scraper keeps fetched reports. For the sitting on 3 March 2020, `bill-intro-1318#` now appears as `budget-1318#`. The changed prefix gives it a different id. The old row had no text and was removed, and its address on the site opens the new one.

A fresh crawl cannot recover everything a previous crawl stored. [Coverage gaps](coverage-gaps.md) lists delisted and renamed reports; [the sample rebuild](report/sample-rebuild-2026-12-06.md) explains what a fresh crawl lacks.

## Sitting responses

The sitting endpoint takes each distinct date and returns the proceedings and supporting lists. The scraper detects the newer format by the presence of `metadata`. Its Parliament-number key is spelled `parlimentNO`.

A date with no sitting can return HTTP 500. The request for 25 December 2012 returned `{"errorCode":500,"description":"Unable to process the request. Please try after sometime."}`. The scraper treats this as transient and retries it. The daily refresh makes an exception for dates with no new search hit: it probes each once without retries. [Refresh behaviour](refresh.md) explains that choice.

## Sections and printed order

Newer sitting sections have neither a report id nor a section id. The `takesSectionVOList` objects include `title`, `subTitle`, `content`, `reportType`, and footnote fields.

The scraper's measurement matches sections to reports by normalized title, then by closest title within the same type. Some sections remain unmatched; [the section comparison](report/post-2012-sections-gap.md) gives the rule and unresolved cases. Assent reports have no section.

A section's position in the list, counted from 1, gives its printed place. For older sittings, the scraper uses a word offset into the full sitting HTML. [The data dictionary](data-dictionary.md) defines these order fields.

## Pictures and attached files

Some reports contain tables, division lists, or text as inline pictures: `<img>` tags with base64 `data:` URIs. The picture bytes arrive in the topic response. The scraper's speech parser drops these tags, and Setup does not fill the pictures table. [The data loss register](data-loss-register.md) records the consequence. A typed reading of a picture is not the source text.

Attached-file addresses come from two sources: the sitting's `annexureList` and `vernacularList`, and links in the report's raw HTML. Neither source contains all the other's addresses. The scraper drops link URLs from its markdown but retains them in raw HTML.

The download's `value` is the part of a listed `filePath` after `solr_files/`, percent-encoded with `/` kept. The path `vernacular-null` means no file. [The file gateway](../gateway/sprs_file.py) implements the request.

Some addresses fail. A real PDF request with `Range: bytes=0-1023` returned HTTP 200 and the whole file, because SPRS ignored the range. The scraper checks files by streaming the response and stopping after the first chunk. [Attached-file pointers](adr/0020-attached-file-pointers.md) explains address storage and checks.

## Committee reports

The separate Select Committee on Bills search lists committee PDFs. Its body has `reportTitle: ""`, `commiteeType: "Select Committee on Bills"`, `parlNO: []`, `fromDate: "01/01/1955"`, `toDate: "MM/DD/YYYY"`, `reqPageNo`, and `parlType: ""`. The key is spelled `commiteeType`, and page numbers start at 1.

The response holds rows in `searchResult` and pagination in `currentPage`, `lastPage`, and `totalRecords`. Rows include `reportId`, `reportTitle`, `reportPath`, `presentationDate`, and `subReports`. [The committee gateway](../gateway/select_committee.py) fetches the list; the scraper does not download these PDFs.

## Crawl pace and firewall challenges

The scraper sends one request at a time, at least 2 seconds apart, including retries. It requires `CRAWL_CONTACT`, the builder's email address or web page, for its user agent.

[The crawl-rate policy](refresh.md#crawl-rate) covers backoff and `Retry-After`. HTTP 403 stops the crawl. Separate crawlers each impose their own pace, so their combined requests can exceed it.

A firewall challenge returns a page instead of report data. [The home Select Committee run](refresh.md#the-home-select-committee-run) documents a search challenge. [The recheck job](refresh.md#the-recheck-job) halts on HTTP 202 with `x-amzn-waf-action: challenge`; it stops rather than attempting to defeat the filter.

## Speaker labels and name files

SPRS supplies speaker labels as printed text, such as "Mr Speaker" and "The Chairman", without a link to a member. Attendance lines also contain printed names. Five scraper resources support name matching:

| Resource | Contents |
|---|---|
| [`utils/names.py`](../utils/names.py) | Honorific removal, name order, spaced initials, spelling normalization, and chair-label detection |
| [`utils/speaker_resolution.py`](../utils/speaker_resolution.py) | Source misspelling corrections and label cleaning before matching |
| [`data/person_name_spellings.json`](../data/person_name_spellings.json) | Alternate spellings, transliterations, other names, and source notes |
| [`data/constituency_names.json`](../data/constituency_names.json) | Constituency-name corrections for attendance lines |
| [`data/person_decisions.json`](../data/person_decisions.json) | Decisions for joining a person's rows |

The scraper stores the speaker name as it appears in the transcript with the title prefix stripped in `speech.speaker`, and the member link in `speech.speaker_id`, which is `NULL` where the match is unresolved. Its member list comes from outside SPRS, so SPRS alone does not supply the matching targets. [The data dictionary](data-dictionary.md) describes the member and person tables. Some hand-kept files refer to database row ids and do not carry to a fresh database; [the sample rebuild](report/sample-rebuild-2026-12-06.md) lists those portability limits.

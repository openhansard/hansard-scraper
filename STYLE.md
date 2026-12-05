# STYLE.md

Coding idioms for this codebase: only the things a contributor would get wrong without being told. Follow them when writing or reviewing code. This file is authoritative on what the rules are.

**Enforcement.** `ruff` owns import order and unused names (`I`, `F`), annotation presence (`ANN`, minus `ANN204` because `__init__` takes no return annotation), `else` after an exit (`RET505` to `RET508`), the bare variable before a `return` (`RET504`), blind `except` (`BLE001`), magic-number comparisons (`PLR2004`), `print()` (`T201`, `T203`), naive `datetime` (`DTZ003`, `DTZ005`) and module-level `global` writes (`PLW0603`). See `pyproject.toml [tool.ruff.lint]`; `ANN204` is the one ignored code. Everything else below is enforced by review. `ruff format` owns layout, and CI runs `ruff format --check .`.

**Scope.** Every Python file in the app layers, `scripts/` and `tests/`. Shipped migrations in `alembic/versions/` are exempt and are never edited; `alembic/script.py.mako` is in scope, so new migrations start compliant.

**Grades.** `blocking`: a reviewer blocks the change on it. `expected`: the default; deviating needs a reason stated in the commit. `expected†`: `expected`, with one recorded carve-out in the rule text. `taste`: a suggestion; the author decides. **Preference**: the default where a technical alternative exists. A rule yields only to a demonstrated technical cost, never to a style preference. Never flatten a `taste` into a "must".

**Counter-sites.** Where a rule has live counter-sites, they are accepted until a deliberate sweep changes them everywhere. Consistency outranks correctness at the level of style: a defect that is uniform across the codebase stays uniform until one change fixes every site. New code never joins a divergence. The style sweep that introduced this file was that deliberate sweep, so the tree should hold no counter-sites today; any you find is a bug in the sweep, not a precedent.

---

## Naming

The layer decides the name's shape. `expected`

| Thing | Pattern | Example |
|---|---|---|
| CRUD class | `CRUD` + PascalCase table | `CRUDSpeech` |
| CRUD method | verb, or verb + the columns it filters on | `create_many`, `get_by_sitting_dates` |
| Service function | snake_case verb phrase; a builder is `build_` + the entity it returns | `build_report`, `build_sitting` |
| Populate stage | `populate_` + plural entity, in a module of the same name | `populate_speeches` in `populate/speeches.py` |
| Gateway function | `get_` + what the call fetches + `_response` | `get_hansard_topic_response` |
| Schema (API shape) | PascalCase noun for the payload | `HansardSearchResult` |
| Table class | PascalCase noun, one per table | `Sitting`, `Attendance` |
| Exception class, all in `exceptions.py` | `Hansard` + noun + `Error` | `HansardGatewayError` |

The affix carries type, purity, state and intended use, so the reader never opens the body to find out. Never Hungarian notation. `expected`

| Affix | Applies to | Example |
|---|---|---|
| `is_` | every boolean variable and parameter | `is_present`, `is_drop_cap` |
| `_is_` | pure boolean-returning private helper, about a state that already holds | `_is_section_header_speaker` |
| `_should_` | pure boolean-returning private helper, deciding an action not yet taken | no site yet; the shape is `_should_retry_page` |
| `_get_` | value-returning private helper | `_get_membership_label` |
| `_verb_noun` | side-effecting or transforming private helper (never `_do_`) | `_merge_wrapped_bold_lines` |
| `_at` | timestamps, where a model takes one | no column yet |
| `{key}_to_{value}` | dicts and mappings | `_OCR_FORM_TO_CORRECTED_NAME`, `holder_by_role` is the same idea read backwards and is not the pattern |
| `noun_to_verb` | an object held in order to act on it | `sitting_dates_to_fetch`, `sittings_to_process` |
| `error` | the variable bound by `except ... as` | `error`, `error_to_record`, `unexpected_failure` |

When naming the variable that holds a call's result, strip only `get_` from the function name: `get_hansard_topic_response` fills a `hansard_topic_response`.

**Do not add the `validated_` / `unvalidated_` variable prefix**, in any layer. Name the variable for what it is and validate it; reassigning the same value to a second name to record that a check happened is noise the reader has to track. The same defect recurs whenever a qualifier only restates what the context already implies.

- `expected`: **Name the function for what it returns or mutates, and propagate a rename everywhere.** When the returned type's name changes, the rename travels through the service, the populate stage, the scripts and every import list in the same commit. A populate module's name matches its function's name: `populate/speeches.py` holds `populate_speeches`. Never join branches with `or` in the name; the branching is irrelevant to the caller, so name the function for the end goal, not the paths it takes.
- `expected`: **`is_` is not optional on a boolean.** Every boolean variable and parameter takes `is_`; a boolean constant takes `IS_`. Column names on the tables already follow this (`is_present`, `is_member`, `is_legislative_assembly`).
- `expected`: **Spell the domain object out in full.** No abbreviations ever, and no bare `response`, `row` or `result` where the type is more specific. Loop variables too: `for speaker in speakers`, never `for s in speakers`. An `enumerate` counter may be `i` only when the index has no domain meaning; a regex match is `match`, a caught exception is `error`. One exemption: a column or alias that mirrors the source API keeps the API's spelling (`parl_no`, `sno`, `ptba_from`), because the raw tables store the response exactly as received. The variable that reads it does not: `parliament_number = sitting.parlement_no`.
- `expected`: **A name is guessable from the import path alone.** A reader holding only the path and the name must be able to guess what the thing is and how it is grouped. Spelling a word out in full does not save it: a name for a container or a metaphor rather than the domain is still wrong. A vendor's product name is an implementation detail and never reaches a module or function name: the module that calls `html2text` is `utils/markdown_parser.py`, not `utils/html2text_parser.py`.
- `expected`: **One word per concept, and the domain prefix on every exception class.** The repo's word is `Hansard`; the same noun appears in the class name and in the message it carries.
- `expected`: **The caught exception is `error`.** Where the handler holds it in order to hand it to something else, it takes the `noun_to_verb` affix above: `error_to_record`, `error_to_raise`. A parameter that only reads the exception it was handed is plain `error`. Where a `BaseException` catch-all sits beside a typed handler in the same `try`, the catch-all is `unexpected_failure`, so the two blocks do not read alike. `e` and `exc` are out under *Spell the domain object out in full*.

  ```python
  # gateway/hansard_topic.py:14-31
  def get_hansard_topic_response(report_id: str) -> HansardTopicResponse:
      try:
          response = send_with_retry(
              partial(
                  requests.post,
                  url=settings.hansard_topic_url,
                  json={"id": report_id},
                  headers=CRAWL_HEADERS,
                  timeout=REQUEST_TIMEOUT_SECONDS,
              )
          )
          return HansardTopicResponse(**response.json())
      except requests.exceptions.RequestException as error:
          raise HansardGatewayError(f"Topic request failed for {report_id}") from error
      except ValueError as error:
          raise HansardGatewayError(f"Topic request failed for {report_id}") from error
      except TypeError as error:
          raise HansardGatewayError(f"Topic request failed for {report_id}") from error
  ```

- `expected`: **No hedge words in a name** (`_if_needed`, `_maybe_`). A hedge describes optional behaviour, which belongs in the logic, not the name.
- `expected`: **Validators come in exactly two shapes.** `get_validated_*` returns the validated object or raises; use it when the caller needs the object. `validate_can_*` returns `None` and raises; use it for a gate the caller only needs to know passed. Never return `True`/`False` from either: a boolean forces the caller to branch, raising makes the failure path unambiguous. The repo has no site yet; this governs the first one.

---

## Layers

The layer table in `CLAUDE.md` says where code goes. These rules say what each layer may do once it is there.

- `expected†`: **CRUD does one C/R/U/D on what it is handed.** A method that queries *and* mutates is two methods, and the decision between them belongs to the populate stage. The method takes the row it is given rather than looking it up itself.
- `blocking`: **CRUD holds no business rule, on either side.** **Reading:** every filter value is a parameter and the name lists the columns filtered on, never the concept the caller has in mind. `get_report_ids_by_speaker_id_null_and_speaker_regex(pattern)`, never `get_report_ids_with_unlinked_speaker(pattern)`. A sampling loop over parliaments and report types is a script's job, not a CRUD method's. **Writing:** the test is how many attributes the method writes and whether its name identifies them. A domain verb is right for a **single** attribute the name names: `set_speaker_ids_bulk` writes `speaker_id` and nothing else. Once a method writes several attributes a reader cannot infer, it is a general `update_` taking those fields. **Returning:** SQLModel objects, primitives, or a list of the projection dataclass declared beside the method; never a dict or tuple built inside CRUD, and nothing no caller consumes.
- `expected`: **A lookup names every filter it applies**, with `_and_` between them: `get_by_sitting_date_and_markdown_content_not_null`.
- `expected`: **Instantiate CRUD and call it in one expression:** `speakers = CRUDSpeaker(session).get_all()`. Never bind the instance to a variable first: it holds no reusable state, so the intermediate name buys nothing and reads as though it did. A loop that writes in batches calls `CRUDSpeech(session).create_many(batch)` each time.
- `expected†`: **`services/` and `utils/` take data and return data or raise.** No session, no HTTP, no hidden mutation; that is what makes them safe to import from any layer. A function takes the values it reads, not the object holding them: pass primitives, and pass the row only once that would mean three or more arguments. A pure function belongs in `utils/`, and a function is never defined inside another function. One licensed impurity: `database/init.py` builds the engine at import, and holds the engine builders (`build_read_only_engine`, `build_repeatable_read_engine`), because every session comes from it. A second: `utils/data_files.py` reads the hand-kept files of `data/`, because each is parsed once through its schema there. Neither generalises.
- `blocking`: **Never share sideways between peers at the same layer.** Two peers are never collapsed into each other; where sharing genuinely is right it comes from a *lower* layer, because sideways sharing couples peers and invites circular imports. **For two `services/` or two `gateway/` modules, that lower layer is `utils/`**: the name helpers that `services/attendance.py` and `services/person.py` both need live in `utils/names.py`, and importing them is required rather than merely tolerated. The constraint that keeps it safe is directional: `utils/` imports nothing from `services/`, `gateway/`, `crud/` or `database/`. Not a licence to reach into `utils/` for anything impure; if the shared thing needs a `Session`, it is not a `utils/` candidate. `populate/` is the one layer that may import from every other, and `scripts/` may import from any layer below `populate/` plus `populate/`'s constants.
- `expected` (judgement call): **Collapse duplication only when it is mechanically identical *and* its meaning is fixed.** Duplicate when the copies encode rules that could plausibly diverge, even if they are byte-identical today. The sync and async pairs in `gateway/` are the licensed duplicate: they differ in transport and nothing else.
- `taste`: **A shared base class for two tables is a judgement call**, in four criteria: a short file does not need one; a file becoming excessively long may use one to shorten it; a **1-1 mapping** may be considered; **non-1-1 is generally a bad idea**, because a base plus extensions forces the reader to assemble one class's definition from two places. `Sitting` repeats every column of `HansardSittingDateResponse` on purpose. Never route this to a linter.
- `expected`: **`crud/` is a Table Data Gateway, and a method's name is a claim about the row after the call.** If any legal combination of arguments falsifies that claim, or the method writes anything the name does not state and no parameter supplies, the name asserts a rule the method does not enforce. A wide write gets a typed record only where the same field group already appears in two or more independent signatures on the same model; the record is declared beside the model it describes. Otherwise the method takes exactly the fields it sets, with no optional parameters.
- `expected`: **A gateway is named for the concrete action, returns a parsed model, and does nothing past that.** It maps transport failures (`requests.exceptions.RequestException`, `httpx.RequestError`, a body that is not JSON) to `HansardGatewayError` in one wrapper beside the call, wraps the body in the Pydantic schema for that endpoint, and interprets nothing else. A gateway never decides what a missing field means; that belongs to the populate stage that called it.
- `expected`: **A concern consumed by more than one populate stage is not a stage.** Pure logic goes to `services/`, DB access to `crud/`, a reference table to a constants module beside its readers. Where code goes is `CLAUDE.md`'s table, not this guide's.
- `expected†`: **No helper for logic that is *both* single-use *and* uncomplicated.** The test is a conjunction; both halves must hold before the helper is questionable. A helper called from several places, or carrying real branching, earns its name however short its call list is. Duplicate until the shape is proven. One carve-out even when both halves hold: a one-liner helper is legitimate when its name carries meaning the code cannot express, as `_replace_nbsp_with_space` does in the markdown pipeline; the name stands in for the comment the no-comments rule forbids.
- `expected`: **No indirection that only re-supplies what the call site already has**, including a helper for a value that is already a field on the row.
- `expected`: **A private helper is defined before the function that calls it, and sibling modules stay symmetric.** The helper's `def` goes above its caller, never below; the reader meets it before the code that depends on it. Two modules doing near-identical jobs keep the same shape and the same order (`gateway/hansard_topic.py` and `gateway/hansard_report.py`).
- `expected`: **Early terminate; never declare a variable in order to populate it later.** A function does not assign a value and then reassign it under a condition; each branch states its whole case and returns. The named anti-shape is a local initialised to `None` against the chance a later branch fills it in. Distinct from the no-`else` rule below: that one is about indentation, this one is about mutable locals, and it bites where there is no `else` at all.
- `expected`: **No bare variable that exists only to be returned on the next line.** `x = f(...)` then `return x` names nothing the reader did not have from the call. Two deliberate exceptions: naming a SQLModel `statement` before executing it, and a value named to be passed as a constructor argument. The ban is scoped to a name whose only consumer is the `return` on the very next line; a name consumed by a loop, a dict insertion, or more than one expression is a different shape, and review requires assigning it first rather than building it inline.
- `expected`: **Build only what this iteration needs.** No method for a caller that does not exist yet, no field, no flag, no script option without a user.
- `expected`: **Remove the unused thing *and its whole tail*:** the orphaned exception class, the dataclass field no caller reads, the import and the call it existed for, the CRUD method with no caller.

---

## Control flow and failure

- `expected†`: **Where a function checks and raises, one `if` per failure mode.** Check `None`, missing config, malformed input, and raise a typed exception. A compound `or` guard is split into one `if` per failure mode, even when both raise the same exception, so each mode stays readable and separately raiseable.
- `expected`: **No `else` after an `if` that exits.** When the `if` raises, returns, continues or breaks, the `else` indents the rest of the block for no information. `elif` after an exit is the same defect. Governs every layer.
- `blocking`: **Attempt the operation and catch the failure.** In `services/`, `gateway/`, `crud/` and `populate/`, wrap the work in `try` and catch at the end. **No LBYL pre-check in front of the attempt, including a cheap deterministic one.**

  ```python
  # utils/text.py:17-23: no `if` in front of the attempt
  def _fix_mojibake_run(match: re.Match) -> str:
      try:
          return match.group(0).encode(encoding="cp1252").decode(encoding="utf-8")
      except UnicodeDecodeError:
          return match.group(0)
      except UnicodeEncodeError:
          return match.group(0)
  ```

- `expected`: **A `None` result is a result, not a pre-check, and `is None`, never a falsy check.** Read this immediately after the EAFP rule; the two are constantly confused. Checking a value you *already hold* and acting on it is legal everywhere: the operation already ran and you are handling its result. LBYL is testing a precondition *in order to avoid attempting* the operation. Use `is None` explicitly, because a SQLModel object, a regex match or a `bs4` tag can evaluate falsy in states you did not mean to test for. An emptiness check on a `str` or a `list` (`if not stripped`) is a different question and stays a falsy check.

  ```python
  # Good: services/speech.py:1997-1998: a completed lookup's result, checked
      if report.markdown_content is None:
          return ReportSpeeches([], ReportSkipReason.NO_MARKDOWN_CONTENT)

  # Bad: falsy, not `is None`
          if not match:
              return None
  ```

- `expected`: **Exception handling for a fallible call lives in one wrapper beside it.** A high-level function bundles lower-level calls; it does not also handle their exceptions mid-flight or reach into their details. Handling goes in **one** dedicated wrapper next to the call. The ban is on *chains*, a helper calling a helper calling a helper, not on the single wrapper.
- `expected`: **Inside the wrapper, handling is flat: one `except` per type**, narrowest first, ordered specific-to-general. Never group types in a tuple, even when the handler is identical; handlers diverge, and grouping lets the next person change one without splitting the block first. Never delegate the classification to a separate helper. See `gateway/hansard_topic.py:14-31` above.
- `expected`: **`except Exception` is not a handler, where the catch decides something.** A blind catch routes the bug it was not written for (a typo's `AttributeError`, a `KeyError` from a renamed field) into the branch built for a parse failure, so the real fault surfaces as the wrong outcome. That harm is the test: the ban reaches a catch that degrades into a silent default, and **not** one that logs and re-raises, or that contains failure in work whose collapse must not reach the caller. Where a blind catch is right, `# noqa: BLE001` carries a **reason** a reviewer can argue with (`# noqa: BLE001 a corpus survey must record every failing document, not stop at the first`). A `noqa` reason is a suppression's argument, not a comment, so the no-comments rule does not reach it.
- `expected`: **An unexpected condition raises where it is discovered.** It never degrades into an empty list, a `None`, a silent default, or a partially-completed write.
- `blocking`: **One failure mode, one exception, carried out of the layer that found it.** A gateway failure is a `HansardGatewayError` with a message naming the request that failed; a parse failure, when one is raised, is its own `Hansard` + noun + `Error` subclass of `HansardError` in `exceptions.py` (`HansardSittingReportError`, for a sitting number that is not an integer, is one). An exception must never imply a scenario that did not happen.

---

## Types and data

- `blocking`: **Parse at the boundary before reading a field.** Anything from outside the process (the Hansard API, parliament.gov.sg, a JSON file under `data/`) becomes a Pydantic model before any field is read, because dict access fails where the value is used while validation fails where the schema changed. `gateway/` constructs directly with `Schema(**response.json())`; a `data/` file is read through its getter in `utils/data_files.py`, on `Schema.model_validate_json(...)`.
- `expected`: **The declared type admits only reachable states.** `Optional[T]` only where the value is genuinely absent or unknown; `""` and `[]` instead of nullability; **no field defaults on a schema that models a response**, because a default hides a field the caller forgot. One licensed exception, stated in a NOTE on the schema: an endpoint that returns several body shapes (`getHansardTopic` and `getHansardReport/` also answer with `{errorCode, description}`) gets a schema whose fields are all `Optional` with a `None` default, because the caller reads a missing field as absent, not as an error. **Standing design, not divergence:** the two raw response tables (`HansardWebsiteResponse`, `HansardSittingDateResponse`) declare every field `Optional`, because they store two API formats in one row shape and that is what the DB schema holds. An entity twin (`Report`, `Sitting`) keeps a column `Optional` until a migration makes it NOT NULL, as `Sitting.sitting_date` is. Changing either is a migration, not a style fix.

  ```python
  # Good: database/report.py:61-62
      title: str
      subtitle: Optional[str] = None
  ```

- `expected`: **An id that points at a row is a foreign key, a closed set is an enum, and no string literal stands in for either.** Integer ids across layer boundaries. `report_type` compared to `"motion"` inline is the same mistake as a bare id: the `ReportType` enum exists for it.
- `expected`: **Enum value casing follows the enum's origin, until a column persists it.** An internal lifecycle enum's values are UPPER_SNAKE (`ParsedSpeechType.PARSED = "PARSED"`); an enum mirroring the API's wire vocabulary keeps the API's casing verbatim (`ReportType.ORAL_ANSWER = "oral-answer"`), so raw payload values round-trip without a case transform. The carve-out holds only while the enum stays on the wire: the moment a SQLModel column persists it, its values go UPPER_SNAKE, because SQLAlchemy persists the member *name* and a lowercase value writes a label the Postgres type does not have.
- `expected`: **Several values come back as one typed `@dataclass`, never a tuple, and a `@dataclass` is the fallback, not the first move.** Returning one object is first choice; where a method produces a fixed set of scalars, split it into one method per value rather than wrapping the set in a new type. A tuple makes the caller unpack positionally, so adding a field breaks every call site silently, and `row[4]` assumes the value sits where the writer left it. A CRUD method that selects columns returns a list of a dataclass declared in the same `crud/` module, never a list of tuples (`SpeechRow` in `crud/speech.py:21-28`). A service that consumes such rows imports the dataclass from `crud/`; that import reaches no engine code, so the layer rule holds.

  ```python
  # services/report.py:19-22: two values, one record
  @dataclass(frozen=True)
  class ReportHeader:
      title: str
      subtitle: Optional[str] = None
  ```

- `blocking`: **A mapping that encodes a decision is never a module-level constant.** An exception-to-handler or type-to-branch table hides the classification a screen away from the one `try` that uses it: inline it, and past three branches write an `if`/`return` function instead. A **reference table of domain data** is a different thing and is a module-level constant: `VOLUME_TO_PARLIAMENT`, the OCR corrections, the office holders by date. It sits beside its one reader, or in a constants module when several readers share it, and it is never mutated.
- `expected†`: **Every fixed literal becomes a named module-level constant.** The name is the documentation and one place changes when the value does. Module-private constants take a leading underscore; constants other modules import do not. A sequence constant is a **tuple** and a set constant a **frozenset**, immutable by construction. Integer literals of 1000 or more carry `_` thousands separators: `_WRITE_BATCH = 50_000`.

  ```python
  # utils/markdown_parser.py:10
  _MAX_ADJOURNMENT_CONTINUATIONS = 6

  # services/attendance.py:49-50
  _MIN_SURNAME_LOOKUP_LENGTH = 2
  _MIN_PREFIX_WORD_COUNT = 2
  ```

- `expected`: **A comparison against a fixed number names the number.** Inline, `> 80` is a bound with no subject and no place to change it. HTTP status-code comparisons are the noisy class and still want named constants.
- `expected†`: **Anything that varies by deployment is read from `AppSettings` at the point of use**, not hoisted into a module constant or copied into a local, so it stays overridable. The search page size is `settings.search_page_size`, not a `20` in the gateway. Never a secret in code or in a committed file.
- `expected`: **A model declares its own timestamp default, and its fields come in a fixed order:** primary key, business fields, timestamps, state and boolean fields, foreign key ids, relationships. Reordering an existing table's fields is a schema change and is tracked as its own task, not done in passing.
- `expected`: **A constructed timestamp carries its timezone:** `datetime.now(timezone.utc)`, never the naive `datetime.now()` or the deprecated, and also naive, `datetime.utcnow()`. A naive value written to an aware column is wrong by the host's offset and silent about it. A sitting date parsed from the API's `d-m-yyyy` string is a calendar date, not a timestamp, and stays as the column declares it.
- `expected`: **A CRUD mutation method runs prepare, set, persist, return**, each phase separated by a blank line. Prepare only where there is something to prepare; the blank lines are what make the phases visible. Where a model declares `updated_at`, the method sets the clock itself and never takes a timestamp from its caller. A batch method computes one timestamp before its loop and writes it to every row.
- `expected`: **Filtering, sorting, limiting and batching happen in SQL.** Name the `statement` before executing it, wrap a multi-line chain in one pair of parentheses (never a `\` continuation), and chain separate `.where()` calls rather than passing several filters to one so each reads independently. Bend this only when moving the work would change the result; the populate stages that diff two id sets in Python are the licensed bend, because the sets are small and the diff is the stage's whole logic.

  ```python
  # crud/speech.py:374-387
      def get_rows_by_report_ids(self, report_ids: list[int]) -> list[SpeechRow]:
          statement = (
              select(
                  Speech.id,
                  Speech.ordinal,
                  Speech.speaker,
                  Speech.transcript,
                  Speech.report_id,
                  Speech.speaker_id,
              )
              .where(col(Speech.report_id).in_(report_ids))
              .order_by(Speech.report_id, Speech.ordinal)
          )
          return [SpeechRow(*row) for row in self.session.exec(statement).all()]
  ```

- `expected`: **`*` goes before a dangerous default, nothing else.** Default to no `*`; add it only where a caller accidentally overriding that default would be dangerous, whatever the parameter's type. Not an arity rule and not a boolean-parameter rule.
- `expected`: **Every signature is annotated, parameters and return alike**, on public functions and private helpers equally, **except a class `__init__`, which takes no return annotation.** That carve-out is not a case-by-case argument: `__init__` never gets `-> None`. A value whose shape is genuinely unknown (a JSON tree of either API format) is annotated `object`, not `Any`; `ANN401` stays on and takes no `noqa`.

  ```python
  # crud/speech.py:201-203
  class CRUDSpeech:
      def __init__(self, session: Session):
          self.session = session
  ```

- `expected`: **Pick the construct that compels the caller.** Python's typing is unenforced, so the signature does the work: an enum parameter the editor flags, a frozen structure that cannot be mutated, a declared schema instead of `dict`, a `Field` that rejects the bad value.

---

## Comments, diffs and migrations

- `blocking`: **A comment or a docstring is an admission the code failed to say it.** Delete both by default. Exactly three survivors: a `TODO` naming a known-temporary state; a `NOTE` on correct code that looks wrong, explaining *why* rather than *what*; and an inline annotation on an enum member, or an entry in a reference table, whose triggering condition or source is **impossible** to infer from the code: big picture, no implementation detail, eight words. The third is not a softer `NOTE`: a `NOTE` defends code a reader would misread, this one supplies a fact the code cannot contain, such as the volume range an OCR correction was seen in. "Impossible to infer", not "helpful", is the test. A regex's example input is inferable from the pattern and goes.
- `expected`: **Where the repo has no convention for a mechanism, add nothing.** An ad-hoc `logger` call goes on sight, and a log line whose only justification is debugging convenience is declined. The convention that exists: a populate stage logs one line per processed item and one summary line.
- `expected`: **When you do log, it is Loguru's `logger`, never `print()`.** `print()` bypasses the sink configured in `logs.py`, so the line carries no level and never reaches the log file. One carve-out: a script whose stdout *is* its output, such as a JSON template another program reads, writes that output with `print` under `# noqa: T201` carrying that reason; its progress lines still go to `logger`.
- `expected`: **Match the way it is already done here, even when the local choice is worse.** Settle a dispute by the majority of existing untouched code, name the canonical module to copy from, and raise standardisation as its own change rather than fixing it in passing. The one documented exception is the aware-timestamp rule above, which stops a naive `datetime` from spreading even where the local majority is already naive.
- `blocking`: **A cross-cutting mechanism is implemented everywhere or nowhere.** A mechanism is cross-cutting when its value depends on being applied uniformly, as opposed to a local feature that merely happens to be reusable. A mechanism that spans the codebase (outbound-call timeouts, retry, batching) ships in one deliberate full sweep that decides it for every site, or it does not ship at all; adding it piecemeal in whichever change first happens to need it is refused at review.
- `expected`: **Every changed line traces to the task.** Revert out-of-scope edits, and say any deliberate gap out loud: a `TODO`, a written note, or an explicit "not in scope", rather than leaving it silent.
- `blocking`: **A migration keeps the chain single-headed.** One head, a `down_revision` pointing at the real predecessor, and `python -m alembic check` clean before the commit. Two changes adding a migration on the same predecessor fork the chain and break `alembic upgrade head` outright; check `python -m alembic heads` returns exactly one head, and join a real fork with a merge revision.

---

## Two carried preferences

- **Preference**: **Repeat the comparison in full rather than using `in` / `not in` against a literal.** Each condition stays independently readable, and a future condition cannot silently fold into the group. Membership in a named reference table (`speaker in NON_SPEAKERS`) is a lookup, not a comparison, and is not what this governs.

  ```python
  # Good
      if report_type != ReportType.PRESIDENT_ADDRESS and report_type != ReportType.ATBP:
          return parsed

  # Bad
      if report_type in ("president-address", "atbp"):
  ```

- **Preference**: **`Optional[T]`, never `T | None`.** Chosen for consistency with the existing uses across `schemas/` and `database/`; ruff's `UP007` is deliberately not enabled. Do not write new `T | None`, and do not migrate existing `Optional[T]`.

---

## Sweep rulings

Decisions made while the guide was applied to the whole tree, kept here so the next sweep does not relitigate them.

1. An inline regex predicate keeps its truthiness test (`if _RE.search(text):`). Only a match bound to a name is tested with `is None`.
2. A `str` constant that serves `in` on single characters stays a `str`. An empty string is `in` any `str` and in no frozenset, so the change would alter a result.
3. `_build_`, `_parse_`, `_extract_` and `_classify_` are transforming helper verbs under `_verb_noun`. `_get_` is for a value lookup only.
4. A per-module timeout constant may repeat across modules while `AppSettings` has no timeout field.
5. A `NOTE` starts lowercase after `NOTE:` and says why the code looks wrong, never what it does.
6. The eight-word cap on a reference-table annotation is counted, not estimated.
7. A `StrEnum` member is compared through the member (`report_type == ReportType.MOTION`), never through the wire literal, and `in` against a tuple of literals is written out as a chain of `!=`.
8. A CRUD projection's dataclass is declared in the `crud/` module that returns it and is built positionally in the select's column order, so the SQL does not change.
9. A streamed CRUD read (`yield_per`) wraps each row lazily in a generator expression, so the query still runs at call time and memory use does not change.
10. When removing a dead field leaves a dataclass with one field, the dataclass goes too and the builder returns the inner object.
11. Renaming a variable never changes a log line's text. Log wording changes only under the print-to-logger rule.
12. Where the pure helpers of two `services/` peers moved to `utils/names.py`, the moved names dropped their leading underscore and no re-export stayed behind; every importer names the new home.
13. A gateway picks the response schema by the only discriminator the API offers. For `getHansardReport/` that is the shape of the body (a `metadata` key means the nested format), and the populate stage dispatches on the model type to pick the builder. The sitting date was the discriminator until the nested format turned out to start on 10 September 2012, not on `settings.sitting_date_format_change`.
14. NUL bytes are stripped from a sitting-date body in the gateway, before the schema is built, so the stored row is what the schema saw.
15. A comparison against 0 or 1 names no constant, and 0 or 1 as an offset, step, origin or unit (`+ 1`, `days=1`, `range(0, ...)`, `enumerate(x, 1)`) stays inline, as does a literal its keyword already names (`indent=1`). A constant that only names singularity or emptiness is inlined; a 1 that is a threshold or a domain number keeps its name.
16. A pipeline that threads one value through steps written `value = step(value)` is not the declare-then-populate shape, conditional steps included. The banned shape is a local that waits for a later branch to give it its value.
17. An `AppSettings` field declared `Optional` whose `None` means not configured is a designed state. A function that does nothing when it is `None` handles a value it holds; it does not swallow an unexpected condition.
18. A dataclass is declared in the module that builds it, above its first user. A populate stage's carrier type stays in the stage while only the stage reads it, and moves down with its builder when the builder moves.
19. A hand-kept file under `data/` is read once, through its schema, by one `get_<file>()` in `utils/data_files.py`, which turns a `ValidationError` into `HansardDataFileError`. Populate, scripts and tests all call it. It returns the parsed content and derives nothing. See ADR 0012.
20. Known fields are copied by name, one assignment each. A string list of field names driving `getattr` and `setattr` hides which fields a write touches and fails at run time where an attribute fails in the editor.
21. A plan file a script writes and reads back is input on the read, because a reviewer may have changed it. It is parsed through a schema in `schemas/`. The write keeps `json.dumps` so the file's bytes do not change.
22. The helper rules reach `scripts/`. A pure helper with one caller stays beside that caller in every layer; the `utils/` placement rule fires when a second module needs the helper, and two scripts needing one send it to `utils/`.
23. A name imported by another module is public and drops its underscore at the definition and every use. A NOTE licensing a private import is not a licence; the import is.
24. A NOTE stays when deleting it would make a careful reader change the code, and goes when the reader would only learn a fact and leave the code alone; a kept fact moves to the data-loss register row or ADR that covers the rule. A reference table takes one source line of eight words at table level, counted as an entry's annotation is.
25. The never-a-tuple rule governs values that cross a function boundary. A tuple that is a dict or set key, or that one function builds and consumes, is not a return; a positional read on it still becomes unpacking.
26. A parameter that receives a column keeps the column's type. `report_type: str` and `report_version: str` change to the enum in the commit that changes the columns, and compare through the enum member meanwhile.
27. A value is deployment-varying, and an `AppSettings` field, only when two deployments need different values today. A rule of the refresh or a vendor's limit with one value is a module constant.
28. `_has_` joins `_is_` as a pure boolean helper about a present state, read as containment. `_try_` is a hedge; a lookup that may find nothing is `_get_` and returns `Optional`.
29. A dataclass with one field is a wrapper and goes; its builder returns the field. Sweep ruling 10 applies however the dataclass came to hold one field.
30. A private class that one service function builds, mutates and consumes, and that never reaches a caller, is a local data structure and not hidden mutation. Its attributes are annotated.
31. A dataclass whose fields are never reassigned after construction is `frozen=True`. Mutating a container a field holds is not reassignment.
32. The sideways ban governs `services/`, `gateway/`, `populate/` and `scripts/`. `database/` modules import each other to register the class a foreign key or relationship names, and `utils/` modules import each other because no lower layer exists; `gateway/http.py` is the one transport module the gateways share.
33. `row` is the name of the SQLAlchemy `Row` inside the ruling 8 comprehension, where it has no domain type yet. Outside that comprehension a bare `row` is a spelling violation.
34. The no-`else`-after-exit rule names `if` and `elif`. A loop's `else` is the no-`break` branch and stays.
35. A request body sent verbatim keeps its values inline in the API's spelling, like a column that mirrors the source. A value that two requests send takes a name.
36. A CRUD projection field and a CRUD method name keep a column's API spelling, because both name the column. The variable that reads the field spells the domain word.
37. Paginating a list endpoint to a complete result, including re-requests and dedupe by id, is the gateway's fetch and stays in `gateway/`. Reading meaning out of the parsed body (a flag, a name split, an id mapping) is interpretation and lives in `services/`.
38. `Optional[object]` stays on a field the API sends as null; the rule bans needless nullability, not its spelling. A response schema's `= None` default is removed only once a probe shows every hit carries the key, because removing it changes what parses.
39. `tests/` follows the rules about how code reads (names, affixes, annotations, `Optional`, comments, no `else` after an exit) and is exempt from the rules about structure a test exists to cross: the layer table, the sideways ban, named constants for fixture data, the single-use helper test and the comparison-in-full preference inside an `assert`.
40. Code identifiers spell normalize with a z, the spelling of `utils/names.py`; prose keeps British spelling. A value stored in the database keeps its spelling, as an API value does (`"auto:normalised"` in `Person.basis`); no data write follows.
41. A name drops a qualifier that only restates its type or its enclosing function (`db_report_header` in `build_report` is `report_header`), and keeps one that tells it apart from another value of the same kind in the same scope (`raw_title` beside `title`).
42. A record that `scripts/` builds and `crud/` consumes lives in `utils/`, the lowest module both import; `crud/` modules never import each other. A bulk write takes a list of such records, never a dict of tuples or parallel lists.
43. A gateway function is named for the parsed model it returns: `_response` where the body parses into one `...Response` schema, and the item schema's plural where the body is a list parsed one item at a time (`get_hansard_search_results`).
44. A populate helper that logs and moves below `populate/` drops its log lines and returns the fact each line needs, as a frozen dataclass field or an enum member; every populate caller writes the line with identical text and never re-derives the fact from the inputs.
45. A dict read guarded by `in` or `not in` becomes `.get()` with an `is None` test where the dict's values cannot be `None`; `try`/`except KeyError` is for the raise form, and memoisation keeps `not in`.
46. The `{key}_to_{value}` affix is required of a variable or parameter; a field of a lookups record may instead carry the lookup's own name, because the record's name says lookup and the annotation states the mapping.
47. Ruling 7's `!=` chain is for enum members. Two or more string literals compared against one value are a closed set and become a named frozenset tested with `in`.
48. A result that pairs values by position across parallel lists returns one list of records; parallel lists are a tuple spread over fields.
49. A script's entry function is named for the script (`apply_report_titles` in `scripts/apply_report_titles.py`), never `main` or `run`; the `__main__` guard parses arguments and calls it.
50. A write script's check before the write is `_validate_can_<write verb>_<noun>`; a check after the write, or one that runs both before and after it, gates the commit and is `_validate_can_commit_<noun>`.
51. A script's entry function takes the script's name even when that name begins with `validate_`; the validator shapes govern a function whose caller branches on its result, and a `__main__` guard branches on nothing.
52. Ruling 23 reaches tests/ and a name read through an imported module (`module._name`); a function a test must call with its own session is public for that reason alone.
53. A name a test replaces with `monkeypatch.setattr` by string, and never imports or reads, stays private; rulings 23 and 52 reach only a name the test binds.
54. A line-walking parser's state locals (the current speaker, an in-section flag) are the algorithm, not the declare-then-populate shape.
55. `if key not in cache:` memoisation stays. `if key not in mapping: raise` becomes `try: mapping[key]` with `except KeyError`, raising the same exception with the same message.
56. The `if not updates: return 0` guard at the top of a `set_*_bulk` CRUD method stays: it is the method's empty case, not a pre-check before an attempt.
57. A tuple inside a reference table is data and stays; a positional read of it (`term[2]`) becomes unpacking.
58. A single-use one-liner helper whose name says what the code cannot stays under the name carve-out.
59. A lambda is an expression, not a function defined inside a function.
60. `i` is the name of an `i/total` progress counter.
61. A truthiness check on an `Optional[str]` becomes `is None` only where `""` cannot reach the value; otherwise it stays.
62. A module that runs other stages (`script.py`, `populate/refresh_runs.py`) may call another stage's public session-taking entry point, such as `link_speakers_by_report_ids_and_sitting_ids` or `get_attribution_figures`. Pure logic and private helpers still move down, and no other `populate/` module imports a peer.
63. A 0 or 1 that ruling 15 keeps inline is passed by keyword where it is a function argument, so the parameter name does the work a constant would.
64. Ruling 15's domain-number clause reaches 0. A 0 that names a thing (Parliament 0, the Assembly-only row) keeps its name and is compared through it; only a 0 that means none or empty stays inline.
65. A coalescing default (`x or ""` on an `Optional[str]`) is not the falsy check that "`is None`, never a falsy check" bans. The rule governs a test that decides what to do; a default picks a value.
66. A Pydantic validator on a schema or a table class (a `BeforeValidator`, a `model_validator`, a `field_validator`) is part of the type's declaration, not logic the layer table forbids: it narrows what the type admits, which "Pick the construct that compels the caller" asks for. `EmptyStringNoneInt` in `database/report.py`, `strip_nul` on the two sitting tables, and the cross-field validators in `schemas/` stay where they are.
67. Ruling 56 reaches every bulk method that takes a list: the `if not items: return` at the top of an `update_many` or a `delete_by_ids` is the method's empty case, not a pre-check before an attempt.
68. `create` and `create_many` name the insert, not the commit. A method that flushes and one that commits are both `create`; whether the stage commits is the caller's business.
69. A projection dataclass that several selects share keeps a field one select fills with a repeated value or `None`. A second type for one select would make the consumer branch on the shape, and the shared shape is what it consumes. `ReportFrameRow` stays as it is built.
70. The "no field defaults on a schema that models a response" rule reaches a schema the gateway builds from an HTTP response, not only one parsed from a body. `MinutesResponse` declares `waf_action` and `cache_status` without `= None`, and every builder, the test fixtures included, passes both.
71. A group label on a run of fields (`# NOTE: filled by both the old and new API formats`) states a fact a reader leaves the code alone after learning, so it goes under ruling 24. The fact lives in `docs/data-dictionary.md`, which marks each field's format.
72. A `_get_` helper may compute its value from what it is handed, a formatted string, a joined line list, or a derived number included. Ruling 3's transforming verbs are for a helper whose result is a new instance of a named type (a record, a model, a row, a parser state) built from its arguments, or that parses, extracts or classifies text into one. A `_get_` on such a builder becomes `_build_`; a formatter keeps `_get_`.
73. Ruling 23's converse holds for constants, as the rule text says: a constant no other module imports takes the underscore. A public function that nothing imports is not a finding. A `utils/` or `gateway/` helper may take the underscore when nothing imports it, and a script's helpers stay public, because they are its interface to the tests that may come.
74. A function that does work and reports whether it succeeded as a boolean is a check: `check_` + noun, with the caller binding the result to an `is_` name. `is_` on the function itself claims the pure state test the `_is_` affix promises. Changing it to raise is a behaviour change and waits for its own task.
75. The never-a-tuple rule reaches a list of pairs passed as a parameter (`list[tuple[Optional[int], Optional[int]]]`): the pair crosses the boundary inside the list. It becomes a frozen dataclass declared in the module that builds it (`DivisionCounts` in `services/division_list.py`), and the rename travels to every caller in one commit.
76. The plural of a banned bare noun is the same bare noun: `rows`, `rows_before`, and `results` take the type's word as `row` does. `rows` stays only inside the ruling 8 comprehension, as ruling 33 says of `row`.
77. Ruling 31 reaches `tests/`, because it governs how a declaration reads. Appending to a list a field holds is not reassignment, so a recorder whose fields are lists is frozen too.
78. A parameter a library passes positionally is ours to name: the `executemany` of a SQLAlchemy `before_cursor_execute` listener is `is_many`.
79. A boolean a test expects, `Optional[bool]` included, is named for the predicate (`is_covering_expected`), never `is_expected`. The `Optional` does not lift the `is_` rule.
80. `_read_` is a `_verb_noun` verb for a helper that reads a file or a stream; `_read_fixture_bytes` stays. It is not a `_get_` lookup, because the read is the side effect the name declares.
81. A wire literal for an enum member (`"oral-answer"`, `"sprs3"`) is replaced by the member in `tests/` as everywhere else, under rulings 7 and 26. A `StrEnum` member equals its string, so a fixture built with the member stores the same value.
82. A parameter a function takes so that it shares a signature with its siblings, which a caller runs in one loop, is not unused. The four speaker-link passes keep `lookups`.
83. Ruling 20 governs a hand-written list of field names. A fill that copies every column of a model from a built twin of the same model through `model_dump` writes the whole row by construction and hides nothing; `_fill_null_fields` stays.
84. Helpers two populate stages hold with identical bodies and one meaning move to one `services/` module both stages import, as "A concern consumed by more than one populate stage is not a stage" says, when one `services/` module holds every name the body reads. A helper that takes a `Session`, or whose body reads two `services/` peers, stays duplicated in each stage: its shared home would need a sideways import between `services/` peers, which the sideways ban forbids, and `utils/` imports nothing from `services/`. `_build_planned_votes` and `_resolve_candidate` stay in both of their stages for that reason.
85. A `Counter` is a mapping and takes the `{key}_to_{value}` affix: `decade_to_count`, `status_to_count`. A `_counts` suffix names a tally the reader cannot key.
86. Two copies of a helper that differ in the exception they raise are not mechanically identical, because each exception is its caller's failure mode (One failure mode, one exception). The two `_validate_can_open_key` stay.
87. The first day of a year or a month is an origin under ruling 15 and is passed by keyword under ruling 63: `date(year, month=1, day=1)`.
88. Ruling 25 reaches a positional read inside a lambda. The fix is a module-level `_get_` key function that unpacks its argument, since a function inside a function is banned and a lambda cannot unpack; where the key is the tuple itself in order, the `key` argument goes.
89. The eight-word cap of rulings 6 and 24 counts a reference table's source line and an entry's annotation. A `NOTE:` on a table that says why the table looks wrong (why it is explicit, why it holds a case that looks like noise) is a why-NOTE under ruling 5 and takes no word cap.
90. A closed set held as sibling string constants with a tuple that lists them is an enum: a `StrEnum` whose values are the same strings, private where the constants were (`_Side` in `services/division.py`). Named constants satisfy the fixed-literal rule and not "a closed set is an enum". Such an enum's origin, for the casing rule, is the text its values are read from or written to (a stored basis, a JSON key, a word matched in the record), so the values keep that text, as a wire vocabulary keeps the API's casing.
91. Ruling 40 names normalize alone. `_serialise_list` keeps its spelling, and a new identifier takes the spelling its module's neighbours use.
92. Ruling 25 governs tuples. A positional read of the list `str.split` returns stays, because the list's length is the input's and unpacking would raise where the read returns the whole string.
93. A record a script builds only to write as JSON is a `dict`; the schema rule governs data read in (ruling 21), not data written out. A Python sort of rows a CRUD read returned stays where moving it into the read would change the SQL the read emits.
94. Every `noqa` carries a reason, as the rule says of `BLE001`: `import database.act  # noqa: F401 registers the table on the metadata` in `alembic/env.py`, on each line.
95. A table from an enum member to a URL path segment, a file name or a label is reference data and stays a module-level constant. The banned decision table maps a type or an exception to a handler or a branch.
96. A gateway may set a field of its own result record from the transport: the status code, a header, whether the body was empty. Ruling 37's interpretation is reading meaning out of the parsed body.
97. Ruling 49 reaches the top-level entry files: `refresh.py` and `script.py` take an entry function named for the file, and the `__main__` guard parses arguments and calls it, as `refresh_minutes.py` does.
98. A method that overrides a library's keeps the library's parameter names, as a column keeps the API's spelling: `handle_data(self, data, entity_char=False)` stays. The cost is technical. `html2text` calls `handle_data` positionally, so the library would not break on a rename, but basedpyright reports an override whose parameter names differ from the base (`reportIncompatibleMethodOverride`), and the gate would fail.
99. `_RE` is the suffix of a compiled pattern constant, mirroring the `re` module as a column mirrors the API, and it is the majority form (316 compiled pattern constants against 139 `_PATTERN`). The two suffixes coexist until a change of its own makes them one spelling; new code takes `_RE`.
100. A lookup cascade that assigns a name, tests it and returns, then tries the next source under the same name, is ruling 16's threaded value, not declare-then-populate. `canonical_name` in `utils/speaker_resolution.py` stays.
101. A `utils/` record module is named for the write that builds its records when one write builds several (`utils/act_link_update.py` holds `BillUpdate`, `ActUpdate` and `ActHistoryEntryUpdate`), and for the record when it holds one.
102. Ruling 61 settles the falsy checks on `Optional[str]` that a reviewer cannot prove `""` never reaches: the check stays, and the site is not a finding until the proof is written down.
103. A public `get_` is not renamed for the verb its body would earn as a private helper, a builder's `build_` or a file reader's `_read_` included. The tree holds 332 public `get_` against 87 `build_`, with `get_` on most of the builders, so one spelling for the public builders and readers is a standardisation raised as its own change (Comments: "raise standardisation as its own change"), as ruling 99 says of `_RE`. `get_verdicts` and `get_plants` in the flag-listing scripts stay for that reason. Ruling 72 reaches private helpers, and a private wrapper that forwards to a public function takes that function's verb.
104. A function that takes a `Session`, an engine or a connection reads stored state and keeps `_get_`: its result is what the database holds, shaped into a record, not a value fixed by its arguments. `_build_` is for a builder whose result is a function of its arguments alone (`_get_plan(session)` keeps `_get_`; `_build_speech_updates(rows)` takes `_build_`). `_load_` is one site and does not spread.
105. `_read_` is the verb for a helper whose work is input: it opens a file, globs a directory or reads a stream, as `_read_fixture_bytes` and `_read_verdicts` do. One word per concept, so a `_get_` on such a helper is a finding. A helper that walks text already in memory is a parser and takes `_parse_` (`_parse_list`, `_parse_entry_parts`); one that builds a record from a parsed tree, a `bs4` tag say, takes `_build_`.
106. A helper that maps text to an enum member, or to `None`, is a classifier and takes `_classify_`, as `_classify_speech_type` and `_classify_note_kind` in `services/speech.py` do. `_get_` is for a value held or computed; choosing a kind by matching rules is a transform under ruling 3.
107. Ruling 76 reaches every name whose noun is `row` or `rows` where the elements are a typed record, whatever qualifier precedes it: `stored_rows` of `Attendance` is `stored_attendances`. The type's word may be a fragment of the record's name that no other record in scope shares (`speech_row` for `SpeechRow`, `check_rows` for `OfficeCheckRow`). `row` stays where the value is a row of a table in the source and no record types it: an HTML `<tr>` template, the lines of a printed list. A `str` holding printed rows is text and is `rows_text`; the parser that turns it into records takes the record's word.
108. The components of a `date` or `datetime` literal are one printed value and are written positionally: `date(1956, 6, 1)` is a calendar date whose 1 is a domain number under ruling 15, not an origin. Ruling 87 governs an origin computed from a year or month variable, where the keyword says the 1 is the first of the period.
109. A set is closed when the code that holds it compares a value against each member or branches on membership and no free value can flow there. A listing tuple is one sign (ruling 90), a chain of `==` branches on sibling constants another, and a library's fixed vocabulary (difflib's four opcodes) a third, which keeps the library's casing as a wire vocabulary does. Where the same field or return also carries free text, the set is open and the constants stay; where the members repeat another enum's values, no third enum is made. A `StrEnum` whose members several scripts share lives in `enums.py` (`CheckReader`).
110. The fixed-literal rule reaches separators and markers: `", "`, `"\n"`, `"\t"`, `"|"`, `"/"`, `" "`, a quote character, and a `"none"` fallback, as `_SPACE`, `_TABLE_PIPE` and `_LINE_SEPARATOR` show. One constant per module, and every join reads it; where the join is the count line `format_row_counts` (`utils/row_counts.py`) formats, the call replaces the join. Ruling 15's keyword clause reaches strings: a literal passed by the keyword that names it stays inline, and a positional `.decode("utf-8")` takes the keyword rather than a constant. A dict key a library reads as a keyword is the same case.
111. A private helper that returns its input, or a value derived from it, or raises, is a validator and takes the `_get_validated_` shape the rule text names (`_get_validated_file_path`); ruling 72's builder test yields to it, because the raise is what the name must declare.
112. A test helper that seeds rows or runs the code under test in order to return a value keeps `_get_` when the caller reads only the value; the effect is the test's set-up, not the helper's purpose. `_verb_noun` is for a helper called for its effect.
113. `_build_` stays on a helper that assembles a document or a line from parts (`_build_entry_line`, `_build_live_page`): it is a `_verb_noun` transform. Ruling 72 lets a formatter keep `_get_`; it does not take `_build_` from one.
114. A tuple built to be hashed or ordered, a dict or set key, a sort key, a `max` key, stays a tuple whichever boundary it crosses: ruling 25's key clause wins over ruling 75, and the key function ruling 88 prescribes returns one by design. A splat of such a tuple into a constructor is a positional read and is written by name.
115. Ruling 20 governs a copy or a write. A comparison that reports which fields differ reads them through one tuple of names, and the tuple stays, because the names are its output.
116. A dict literal that stands for a file or request body and is parsed through its schema keeps its string values, as ruling 35 keeps a request body's. Ruling 81 reaches a member passed to a parameter or field, or compared with one, in code.
117. A regex group's name is the pattern's own key and is read inline (`match.group("year")`), as the tree does at every site; naming each group once beside its pattern is a standardisation of its own, as ruling 99 says of `_RE`.
118. A `_get_` that returns either a new record or a looked-up object, or either a record or a reason member, is a lookup and keeps `_get_`; ruling 72's builder test applies when every result that is not `None` is a new instance.
119. A URL a gateway sends requests to is an `AppSettings` field beside the host's other request URLs, even with one value today: `hansard_download_url`, read in `gateway/sprs_file.py`. Ruling 27 yields to it. A URL that stands for what the record prints, or a link written into a review packet, stays a module constant under ruling 27 (`services/attached_file.py`, `scripts/build_hand_check_packets.py`), because no override may change what the parser recognises.
120. A field of a schema that models a hand-kept `data/` file, or a file the repo writes and reads back, keeps the file's key, as a column keeps the API's spelling: `source_is_legislative_assembly` in `schemas/speaker_override.py`, and `rows_to_insert`, `rows`, `tokens_lost` and `tokens_gained` in the plan and snapshot schemas. A rename would change the key an older file on disk carries, and an alias would need `by_alias=True` on every write.
121. A boolean variable or parameter read as containment or possession takes `has_`, as ruling 28 gives the `_has_` helper. The `is_` default still governs a boolean that names a state.
122. A guard that tests several fields of one record against one expectation and raises one message naming no field is one failure mode and one `if`. The one-`if`-per-failure-mode rule splits a guard whose branches a reader would describe differently, not one comparison spread over three columns.
123. The never-a-tuple rule does not reach `tests/`. A test helper's tuple return, or an expectation tuple compared with `==`, is fixture data under ruling 39.
124. Ruling 39's exemption for fixture data reaches the constant's shape: a test's module-level fixture constant keeps the type the call or the comparison takes. A sequence nothing reads as a list is a tuple.
125. A fixture's provenance (`# NOTE: trimmed from report 12665`) is a fourth comment survivor: one source line per fixture, counted at eight words. What the fixture shows belongs in the test's name.
126. `value = lookup()` followed by `if value is None: value = fallback` is a coalescing default on a result the function already holds, like ruling 65's `or`, not the declare-then-populate shape.
127. Ruling 45 governs a statement-level guard. A comprehension that filters with `if key in mapping` and reads the mapping in its expression stays, because the `.get()` form needs a walrus the reader has to unwind.
128. Ruling 5's lowercase opening yields to a proper noun or an acronym: `NOTE: Hansard prints`, `NOTE: SPRS sends`.
129. `-1` as `str.find`'s not-found result is the library's own value and stays inline, as 0 and 1 do under ruling 15.
130. An integer that is an identifier, not a quantity, carries no thousands separator: a port, a calendar year, a report or file id.
131. A bounds test that decides whether a next element exists (`if index + 1 < len(rows)`) is a line-walking parser's end-of-sequence decision, like the state locals of ruling 54, not a pre-check in front of an attempt. The EAFP rule governs an operation whose failure is the exceptional path.

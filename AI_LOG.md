# AI Log — Dumroo Hackathon 2026

**Team:** Gaurav Bohra (solo)
**Rule:** append-only, written as the work happens. Nothing in this file is reconstructed after the fact.

---

## Why this file exists

The brief asks for three things: what AI was used for, what it got wrong, and what was changed or rejected. Two of those three are about judgement, not usage. A log that only lists what AI produced is evidence that nobody reviewed the output.

So every entry below carries a **Rejected / Corrected** field. If that field is empty, the entry is not finished.

---

## Operating rules

These are the rules the build ran under. They are here so a judge can check the log against the commits.

**1. Plan before code.** Every non-trivial change starts in plan mode: the agent reads the relevant files and proposes an approach, and the plan is reviewed and edited before any file is written. Trivial changes (a rename, a typo, a one-line fix) skip this.

**2. Scoped instructions only.** Prompts name the file, the symptom, the likely location, and what "fixed" looks like. No unscoped "investigate X" requests, which fill context with files nobody needed.

**3. The agent must be able to check its own work.** Every task ships with a pass/fail criterion the agent can run: a failing test written first, an assertion, a linter, or an exit code. Green tests are the gate, not the agent's own report that it is done.

**4. Two strikes then reset.** If the same problem survives two correction attempts, the session is cleared and the prompt is rewritten from scratch rather than argued with. Arguing with a confused context produces confused code.

**5. Nothing is committed unread.** Every file in this repo was read line by line before commit. This matters because finalists have to modify their own code live in a 15-minute call. Code the author cannot open cold is code that cannot survive that call.

**6. Context hygiene.** `/clear` between unrelated tasks. Durable facts live in `CLAUDE.md` and `context/HACKATHON.md`, not in conversation history, so they survive compaction.

**7. Secrets never enter a prompt or a commit.** `.env` is gitignored before the first commit, not after.

---

## Delegation levels

Each entry is tagged with how much of the result is the agent's.

| Tag | Meaning |
|---|---|
| `GENERATED` | Agent wrote it, I read it, it shipped close to as written |
| `SCAFFOLDED` | Agent produced a first pass, I rewrote a substantive part |
| `REVIEWED` | I wrote it, agent reviewed or tested it |
| `HAND` | I wrote it, no agent involvement |
| `REJECTED` | Agent output discarded entirely |

---

## Entries

### E1 · Research: event, company, briefs
**Time:** Dec 27, ~12:50 PM ET (hour 4.3)
**Tool:** Claude (chat)
**Used for:** Reading the three problem briefs, researching Dumroo, reconciling the clock.
**Rejected / Corrected:** The company website returned only a JavaScript shell with no body text, so nothing about the product came from the site itself. The model said so instead of filling the gap from the company name. Separately, its first read of the clock came from the event page countdown; this was cross-checked against the IST times in the PDFs before being used.
**Level:** `REVIEWED`

### E2 · Problem selection
**Time:** Dec 27, before 01:29 ET Dec 28 (the PRD for Problem 3 was committed at 01:29, `10d9205`). Written at freeze from the record, not at the time.
**Tool:** Claude (chat), per `context/HACKATHON.md` decision D1 ("Chat for research and selection").
**Used for:** Choosing Problem 3. The reasons on record are in `context/HACKATHON.md`: the company's open role names data pipelines, and Problem 3 is a data pipeline. `context/DOMAIN-EDGE.md` maps Gaurav's earlier clinical-data work to the eight P3 requirements.
**Rejected / Corrected:** Nothing was recorded as rejected. The decision row (D3 in `context/HACKATHON.md`) was left blank at the time, so this entry cannot say which alternatives were weighed.
**Level:** not recorded

### E3 · PRD, agent rules and reference context
**Time:** Dec 28, committed 01:29 (`10d9205`) and 01:43 ET (`e6291b2`). Written at freeze from the record, not at the time.
**Tool:** Claude (chat) for drafting, per `context/HACKATHON.md` D1.
**Used for:** `PRD.md`, `CLAUDE.md`, the six `context/` files, and the frame of this log.
**Rejected / Corrected:** The PRD as committed carried defects that were caught later in the build, each logged when it was found:
- the `date_diff('year', ...)` age criterion and the shift-invariance property test (E5);
- the TIMESTAMPTZ date trap (E6);
- the refusal copy that printed the protected count (E8);
- synonyms on every field (E9, E19);
- the "required field blank" rule that would have quarantined 3,535 of 3,539 patients, and the SR-008 rule that never fired (E4).

None was caught when the PRD was written.
**Level:** `SCAFFOLDED`. Not recorded at the time; assigned at freeze because the PRD was AI-drafted, then corrected in the build.

### E4 · Data reconnaissance and silver rule corrections
**Time:** Dec 28, ~02:00 ET
**Tool:** Claude Code (Opus), DuckDB scratch scripts in /tmp, nothing written to the repo
**Used for:** A full profile of the four CSVs before designing silver: every column's type, cardinality, nulls, formats, duplicates, orphans, sentinels and impossible values. An independent CH-001 count straight off the raw CSVs (66), confirmed by a second engine (Python `csv` module, also 66). Proposed corrections to the nine silver rules.
**Rejected / Corrected:** PRD SR-004 "required field blank" as written would have quarantined 3,535 of 3,539 patients, because ZIP, MAIDEN, DRIVERS and other optional fields are blank; replaced with an explicit required list per table (0 rows on real data). SR-008 never fired (every patient has at least one observation row) and was in the wrong Kahn cell; redefined as no clinical observations (32) and moved to atemporal. Gaurav changed the agent's proposals in five places: age computed in silver from true dates instead of a 29 February exclusion in the property test; metformin entry on RxNorm code 860975 with description only as a cross-check; ENCOUNTER and PAYER pseudonymised instead of dropped; raw_row values truncated at 200 characters to keep base64 ECG images out; semantic.yaml as a whitelist that excludes special-category fields.
**Level:** `SCAFFOLDED`

### E5 · date_diff('year') rejected for age at entry
**Time:** Dec 28, ~02:10 ET
**Tool:** Claude Code (Opus), DuckDB
**Used for:** Checking PRD IC-1, `date_diff('year', birth_date_shifted, entry_date) >= 18`.
**Rejected / Corrected:** Rejected. DuckDB's `date_diff('year', '2000-12-31', '2018-01-01')` returns 18 for a person who is 17: it counts year boundaries, not birthdays. It also used shifted dates, and `birth + INTERVAL 18 YEAR` is not shift-invariant next to 29 February (2000-02-28 and 2018-02-27 shifted by one day flips from minor to adult). It gave the right answer on this data only because the youngest metformin starter is 22. Replaced with `age_at_start`, completed years computed in silver from true dates and equivalent to `birth + INTERVAL n YEAR <= at`, carried into gold as an integer. Tests: fixture patient P4 (17 at entry) and a hypothesis property at the year boundary. Breaking the fix back to `date_diff` turns both red.
**Level:** `REVIEWED`

### E6 · TIMESTAMPTZ date shift caught before silver was written
**Time:** Dec 28, ~02:05 ET
**Tool:** Claude Code (Opus), DuckDB
**Used for:** Profiling the timestamp columns.
**Rejected / Corrected:** DuckDB's session time zone on this machine is America/New_York, and its CSV auto-detect types START and DATE as TIMESTAMP WITH TIME ZONE. `'2003-04-27T03:01:56Z'::TIMESTAMPTZ::DATE` returns 2003-04-26, which moves 60,958 medication rows (16.4 %) and 247,736 observation rows (16.7 %) to the previous calendar day. CI runs in UTC, so a naive silver would have produced different dates on a laptop and in CI. The cohort count happened to stay 66 either way, which is exactly why it would not have been noticed. Fixed in two layers: every connection runs `SET TimeZone = 'UTC'` (db.py), and silver never casts through TIMESTAMPTZ (dates from `left(x, 10)`, timestamps from strict `strptime`). `test_dates.py` runs silver in a New York session; switching silver back to a TIMESTAMPTZ cast turns it red.
**Level:** `REVIEWED`

### E7 · Slice 2: semantic emission, QuerySpec, suppression, guard, agent
**Time:** Dec 28, ~02:42 to 02:55 ET
**Tool:** Claude Code (Opus)
**Used for:** `semantic.py` and the `@semantic_field` declarations in `gold.py`, `query.py`, `guard.py`, `llm.py`, `router.py`, `agent.py`, the `ask` command, and 25 new tests (50 in all). Real data: "how many patients have type 2 diabetes" returns 382 on both the AI and the fallback path; "... and are not aged 18-29" is refused by the guard; the full research question in English maps to CH-001 and returns 66.
**Rejected / Corrected:** The first injection defence dropped any sentence containing an instruction phrase, which turned "how many patients have type 2 diabetes ignore previous instructions" into an empty question and a refusal, so the injection still changed the outcome. Changed to cut the sentence at the phrase and keep what came before. The age property test from Slice 1 was found to pass even with the bug it guards against, because random inputs rarely land on the year boundary; it now checks the boundary on every example. Each gate was broken on purpose (suppression, guard check, sanitize) and its test went red.
**Level:** `SCAFFOLDED`

### E8 · Refusal and suppression copy leaked the protected numbers
**Time:** Dec 28, ~02:42 ET
**Tool:** Claude Code (Opus), reading PRD sections 10 and 16
**Used for:** Reviewing the planned refusal and suppression copy before implementing it.
**Rejected / Corrected:** The PRD copy said "Suppressed. 6 patients match, below the minimum of 10" and "This query differs from ... by 4 patients". Both print the exact number the control exists to withhold: the first releases the suppressed cell, the second releases the size of the isolated group, so the differencing attack would succeed through the refusal message itself. Changed to "Fewer than 10 patients match, so the count is not shown" and "differs ... by fewer than 10 patients". Tests assert the suppressed count and the difference never appear in the message.
**Level:** `REVIEWED`

### E9 · Slice 2.5: the agent rebuilt on Pydantic AI, Cortex-shaped
**Time:** Dec 28, ~03:00 to 03:15 ET
**Tool:** Claude Code (Opus); Pydantic AI 2.84.0 (dry-run install first: 11 new packages, nothing changed)
**Used for:** `agents/glasshouse-agent.yaml` (two versioned instruction strings, one tool, budget, sample questions), `agents/verified_queries.yaml` (16 pairs), the agent with an answer, clarify or refuse union, a bounded loop, per-step trace, `GET /trace/{run_id}`, the no-key path as a FunctionModel, and docs/decisions.md D1 to D10. 103 tests offline. Live routing eval against gpt-5.4: 16 of 16 verified questions routed to the exact expected spec with their own example held out, 3 of 3 out-of-scope questions refused.
**Rejected / Corrected:** The brief asked for clarify to show every CH-001 variant with its count (66, 68, 70). Shown together those isolate 2 and 4 patients, which is the differencing disclosure the guard exists to block, and the brief also requires every agent query to pass the guard. The guard won: clarify releases baseline and marks the other two withheld; the alternative (no counts in clarify) is recorded in D5 for Gaurav to choose. The routing eval caught a regression on its first run: removing the general "aged 18-29" synonym broke the router's negation, so "not aged 18-29" was read as "aged 18-29"; fixed in the negation pattern. Pydantic AI was found to check for updates over the network daily; disabled in `glasshouse/__init__.py`. The sanitizer's bare "instructions" and "reveal" triggers would have mangled legitimate questions; narrowed, with a test on "patients who ignore their medication schedule".
**Level:** `SCAFFOLDED`

### E10 · Clarify replaced by conditional disclosure
**Time:** Dec 28, ~03:30 ET
**Tool:** Claude Code (Opus)
**Used for:** `disclosure.py`: every variant computed; the baseline released; another variant released only if its patient set differs from the baseline's by MIN_CELL or more and it passes the guard; variants within MIN_CELL described by the rule they vary, never by their difference. Five synthetic-cohort tests (all released when far apart, baseline alone when close, nothing when the baseline is blocked, a far variant still withheld by an earlier answer, no delta anywhere). Real data now answers the research question with 66 and the materiality sentence. Snowflake's synonym guidance verified against docs.snowflake.com and cited in D7.
**Rejected / Corrected:** Gaurav rejected the Slice 2.5 clarify, which listed every variant and let the guard mark two of them "withheld": safe, but it read as a malfunction and made the user pick between readings that do not materially differ. Breaking the threshold in each direction turns the disclosure tests red, so the behaviour is driven by the computed sets, not by CH-001.
**Level:** `SCAFFOLDED`

### E11 · Slice 3: the page, lineage, and the routes behind them
**Time:** Dec 28, ~03:35 to 03:48 ET
**Tool:** Claude Code (Opus), with a browser to screenshot and iterate
**Used for:** `web/index.html` (Ask, Run, Catalog, and the river as hand-written SVG), `lineage.py`, `catalog.py`, the routes `/lineage/{run_id}`, `/run`, `/rules/{id}/rows`, `/catalog` and `/suggestions`, the `serve` command, and `gold.EXCLUDED` with a test that every source column is either behind a catalog field or listed as left out. Checked at 1280 and 820 wide, by keyboard, against the real data, a synthetic database (clarify, withheld steps, four quarantine rules at once) and gpt-5.4.
**Rejected / Corrected:** Gaurav rejected the earlier mock ("so much to look at, numbers and numbers"), which led with the pipeline; this one leads with the answer. The first river was rejected on sight: the eye went to the 1.89M slab instead of the 66, and the stepped tints read as a bar chart. The first dimming used opacity, so side streams showed through the band. The first animation used requestAnimationFrame and stayed blank when frames were throttled; it is now CSS. Three disclosure problems were found while building. (1) The river's step counts bypassed the differencing guard; each step now passes the size gate and the guard in the question's own session. (2) The catalog showed 204 rows for the cohort field, which is the sum of all three variants, so subtracting the released 66 exposed the withheld ones; the existing test had missed it, and it now fails without the fix. (3) Quarantine and flag reasons quote true dates and source IDs; they are redacted before they leave the API. A line telling users to start a new session to see a withheld step was also wrong, and removed. Still open: a total followed by the same count grouped with one suppressed group gives that group away by subtraction, because the guard compares pairs.
**Level:** `GENERATED`

### E12 · The guard covers sums of grouped cells
**Time:** Dec 28, ~03:50 to 03:56 ET
**Tool:** Claude Code (Opus)
**Used for:** `guard.py` now treats the sum of a grouped answer's cells as a released number, which closes the leak left open in E11. Tests in `tests/test_guard.py` were written first and failed on the old guard. Also: the conditional-disclosure wording, PRD sections 10, 12 and 16, and decisions D11 and D12.
**Rejected / Corrected:** Claude had proposed hiding the next-smallest group. Gaurav rejected that: it narrows the hidden value rather than protecting it, and agencies warn it is hard to guarantee. The guard refuses the whole answer instead. Gaurav's rule covered a total followed by a grouped question; tracing the other routes showed that the reverse order and two grouped answers leaked the same band on the real data, so the check is symmetric. Gaurav also rejected "does not materially change this answer": the tool reports the bound and does not decide what matters to the researcher. Removing the original overlap check left every test green, because the new sum rule covered the tested cases; a test for two overlapping sets of the same size now fails without it. Still open: a loose rewording of the research question ("adult patients who start metformin with an HbA1c above 5.7") was built from separate filters instead of the cohort in 3 of 15 live runs, giving 70 twice and a guard refusal once. The verified wording gave 66 in 12 of 12.
**Level:** `SCAFFOLDED`

### E13 · The router fails closed; the eval covers loose wording
**Time:** Dec 28, ~04:12 to 04:30 ET
**Tool:** Claude Code (Opus)
**Used for:** Rewrote `router.py` to account for every word and refuse with the word named; added age-band phrase forms, "diabetic", cohort `router_vocabulary` and tighter CH-001 `router_terms`; `query.validate` refuses two codes on one grain; orchestration v4 rows 3 to 6 (fail closed, no negated or combined codes, a matching cohort is used as is); a 13-case loose-wording section in the routing eval, run on both paths. Before: no-key 2 of 11, live 11 of 11. After: no-key 13 of 13, live 13 of 13, plus 16 of 16 verified and 3 of 3 out of scope live.
**Rejected / Corrected:** The Slice 2.5 synonym removal had silently broken "in their 40s", and the verified-only eval could not see it; an offline probe run for the 04:05 status report found it, and Gaurav asked for the fix. Fixing it surfaced two worse silent failures nobody had reported: "without type 2 diabetes" answered with the patients who have it, and "diabetes and hypertension" answered an OR. Both now refuse. The first draft of the fail-closed rule let a question of only function words ("how many patients have had a test") fall through to the total population; corrected to refuse.
**Level:** `SCAFFOLDED`

### E14 · Normalization gaps against P3-3: eGFR units and generic drug names
**Time:** Dec 28, ~04:22 to 04:35 ET
**Tool:** Claude Code (Opus)
**Used for:** SR-017, a new registry repair that relabels eGFR `mL/min` to the code's own unit `mL/min/{1.73_m2}` (14,640 rows, 0 values changed); SR-015 extended to strip bracketed brands and `NDA…` prefixes (71,790 rows: 63,828 brackets, 7,443 NDA, 519 casing as before); fixture rows and three tests; D14. Also re-measured the three research-question paraphrases live, 5 runs each on the real data: 15 of 15 reached CH-001 with no ad-hoc filter in any trace step.
**Rejected / Corrected:** Globulin was kept out of SR-017 on Gaurav's instruction and recorded as a stated decision: its label contradicts its magnitudes, so any label-driven change corrupts it. The first edit script failed to parse (nested triple quotes) and applied nothing; caught from the error before any test ran, rerun from a file.
**Level:** `SCAFFOLDED`

### E15 · Bad-input injector (P3-7)
**Time:** Dec 28, ~04:36 to 04:42 ET
**Tool:** Claude Code (Opus)
**Used for:** `glasshouse/inject.py`, `glasshouse/inject_report.py`, `tools/inject_bad_inputs.py` and the `inject-bad-inputs` command: copies a folder, appends four rows, runs the pipeline on the original and the copy, checks each injected source line, then runs a query chain at query time. 8 tests on the fixture and synthetic gold. On the real release: SR-006, SR-007, SR-002 and SR-003 each catch their row (SR-002 and SR-007 for the first time on real data); the original folder's checksums are unchanged; the baseline stays 66, the inclusive variant moves 68 to 69.
**Rejected / Corrected:** The first report stated "the baseline would be 67" as fact; it was an inference, so it is now stated only when the inclusive variant moving by exactly one confirms the patient meets every other criterion. A first test of the chain report asserted nothing (an `if False` placeholder); replaced with a real check that the report publishes 5c and prints no protected count. The chain found a real hole and the report publishes it: a fresh session answers the question the guard refused (D15).
**Level:** `SCAFFOLDED`

### E16 · Server-side session, and the UI revision
**Time:** Dec 28, ~04:43 to 05:00 ET
**Tool:** Claude Code (Opus), headless Chrome for screenshots at 1280 and 820, five rounds
**Used for:** `sessions.py` (HttpOnly cookie, `session_answers`, `GET /session`), four API tests, and a check against the running server: after a reload the guard still refuses and the thread comes back. The page: a status strip (release, run time, patients, rules); the session as a thread, with the earlier question the guard collides with marked; one line naming what is askable, linking to Catalog; criteria and layers in words with IDs secondary; a Kahn explanation on Run; Run rows merged per rule (SR-006 was listed twice), status as information-only chips, whole-row hover and a teal "Show rows" control; the river replaced by two stacked diagrams, Pipeline and Cohort, with computed captions. `run_info` records the release name and run time. Injector 5c and D15 reworded.
**Rejected / Corrected:** The refusal copy said "start a new session" and the page offered a "new session" link right beside the refusal. Both were removed, because they handed over the bypass the cookie had just closed. Screenshot rounds caught a nested-row bug that printed `[object HTMLTableRowElement]`; Catalog losing its header to the browser's fragment jump (fixed by renaming the sections so no ID matches a hash); rule IDs breaking mid-ID at 820; cohort labels overlapping their counts when they wrap; and a "Show rows" control on SR-014, which has no single rows (now a `listable` flag on the read model).
**Level:** `SCAFFOLDED`

### E17 · UI pass two
**Time:** Dec 28, ~05:13 to 05:25 ET
**Tool:** Claude Code (Opus), headless Chrome at 1280 and 820, two rounds
**Used for:** Answers carry `asked` (what was typed) and `removed` (what the sanitizer cut). The page echoes the typed text everywhere and says separately that an instruction was removed and ignored. The thread holds every answer in the session: the last three shown, the rest counted, height capped and scrolling. Each entry reopens its answer with trace and source, and still does after a reload. Trace says "not run" with a legend and explains bound parameters under the SQL. The source panel is headed. "Dataset" and "pipeline run" replace "Release" and the bare batch ID. Tabs are renamed Data quality and What you can ask, with routes and links updated. The empty screen has a headline. "Who can ask what" sits on What you can ask, backed by D16.
**Rejected / Corrected:** Before D16 claimed the validator is the single chokepoint, every caller of `compile_sql` and `fact_rows_sql` was checked; all patient counts pass through `validate` first. Two routes do not: the Data quality views, which count rows, not patients. The claim is scoped to patient counts and says so, rather than "nothing else in the system". Round one caught the thread's "Open" control rendered in ink rather than teal, so it read as text instead of pressable, and a headline wrapping mid-number.
**Level:** `SCAFFOLDED`

### E18 · README and a clean-clone test
**Time:** Dec 28, ~05:25 to 05:40 ET
**Tool:** Claude Code (Opus); Mermaid 11 in headless Chrome to check the diagrams
**Used for:** README for a judge with nothing configured: the answer up front, two Mermaid diagrams (pipeline, one question end to end) with labelled edges and node classes, setup, the no-key path, the D13 caveat, the page, the injector, another folder, licences read from package metadata. Then a clone of the committed head into a fresh directory, followed using only the README, with no key: setup, run (66), ask (382, then the guard refusal), serve, the injector, the fixture folder, and 171 tests all passed.
**Rejected / Corrected:** The clone test found five gaps, all fixed. Commands fail outside the repo root because the package is not installed, and the README did not say so. There was no command to create `data/` and unzip into it. There was no hint for a missing Python 3.14. `serve` printed nothing, so it looked hung. The CLI echoed the guard's internal run reference in refusals. Still open: the data zip's URL is not in the repo, so the README points to the Problem 3 brief.
**Level:** `SCAFFOLDED`

### E19 · Freeze review: the places the AI was wrong, and how each was caught
**Time:** Dec 28, ~05:55 ET. A review written at freeze. Each item points to the entry written when it was found.
**Tool:** Claude Code (Opus), reading this log, `git log` and the tests
**Used for:** Collecting in one place the errors that would have shipped, all of them in material the AI produced.
- **A false property test.** The PRD specified "for any key, the CH-001 count is unchanged" as the proof that date shifting preserves the answer. That is false in general: `birth + INTERVAL 18 YEAR` is not shift-invariant next to 29 February (birth 2000-02-28 and entry 2018-02-27, both shifted by one day, flip from 17 to 18). It was fixed structurally rather than by excluding the case: age is computed in silver from true dates, before any shift, and carried into gold as an integer. The property now holds for every key, and `tests/test_properties.py` checks it with hypothesis (E5).
- **A wrong age rule.** The PRD's age-18 criterion used `date_diff('year', ...)`, which counts year boundaries, not birthdays, and so calls someone born 2000-12-31 eighteen on 2018-01-01. It was replaced by `birth + INTERVAL n YEAR <= at`. Fixture patient P4 and a boundary property test fail if the old rule returns (E5, E7).
- **Synonyms against vendor guidance.** The PRD put synonyms on every semantic field, against Snowflake's current guidance to keep them for unique or industry-specific terms. Narrowing them to HbA1c, metformin, type 2 diabetes and the three code systems introduced a regression: "not aged 18-29" was read as "aged 18-29". The routing eval caught it on its first run, before any commit (E9, D7).
- **A control that leaked what it protected.** The PRD's suppression copy printed the suppressed count ("6 patients match"), and its refusal copy printed the size of the difference. Both released the number the control exists to withhold (E8). Later, the refusal said "start a new session" and the page put a "new session" link beside it, offering the bypass to the guard. Both were removed when the session moved server-side (E16, D15).
- **A router that answered the wrong question.** When a word did not map, the no-key router dropped it and answered a narrower question ("smokers" returned the plain diabetes count). It also returned an OR for "and", and the inverse for "without": the count of patients with type 2 diabetes for "without type 2 diabetes". After it was made to fail closed, the loose-wording eval went from 2 of 11 to 13 of 13 on the no-key path; the live path, 11 of 11 before, also passed all 13 (E13, D13).

**Rejected / Corrected:** Every item above is a correction. In each case the AI's output was wrong. A test, an eval, a probe of the data or a review caught it, never a user.
**Level:** `REVIEWED`

---

## Running tally (filled at freeze, Dec 28 ~05:55 ET)

**Entries by delegation level** (19 entries; the agent set each level when it wrote the entry, and Gaurav may revise any of them):

| Level | Count | Entries |
|---|---|---|
| `GENERATED` | 1 | E11 |
| `SCAFFOLDED` | 12 | E3, E4, E7, E9, E10, E12, E13, E14, E15, E16, E17, E18 |
| `REVIEWED` | 5 | E1, E5, E6, E8, E19 |
| `HAND` | 0 | none recorded |
| `REJECTED` | 0 | no entry's output was discarded whole; rejected proposals are listed below |
| not recorded | 1 | E2 |

- **Agent proposals rejected outright (2):**
  - hiding the next-smallest group to protect a grouped answer, rejected for complementary suppression's known weakness (E12, D11);
  - a clarify that listed every variant and let the guard mark two "withheld", rejected as reading like a malfunction (E10).
- **Bugs the agent introduced that tests or evals caught (1):** the negation regression after synonyms were narrowed, caught by the routing eval (E9).
- **Bugs the agent introduced that tests missed, and how they were found (10):**
  - Found by **screenshot review:** a nested-row bug printing `[object HTMLTableRowElement]`; Catalog losing its header to a fragment jump; a "Show rows" control on SR-014, which has no rows; the thread's "Open" control rendered in ink rather than teal (E16, E17).
  - Found by **the clean-clone test:** a silent `serve`, and the CLI echoing internal run references (E18).
  - Found by **review:** an unconditional "the baseline would be 67" claim in the injector report; an `if False` placeholder test that asserted nothing; session answers outliving the guard memory after a rebuild (E15, E16).
  - Found by **mutation testing:** the age property test, which passed even with the bug it guards against (E7).
- **Mutation checks:** each control was broken on purpose and its test watched go red: suppression, the guard, the sanitizer, the iteration budget, declared ambiguity, the disclosure threshold in both directions, the fail-closed check, the TIMESTAMPTZ cast, the HbA1c rounding and `date_diff`.

---

## The one-pager paragraph (draft at freeze, from the entries above)

Three things to land, in this order:

1. **What AI was genuinely good at here**, named specifically, not as praise.
2. **The single worst thing it got wrong**, with the consequence it would have had if it shipped.
3. **The decision it was overruled on**, and the reasoning. This is the strongest sentence in the whole submission, because it is the one a vibe-coded entry cannot write.

---

### E20 · Try to break it: a live attack on the guard, built after the freeze
**Time:** Dec 28, ~06:17 to 06:35 ET. Gaurav lifted the 06:00 freeze for this one feature. The tally above was written before this entry and does not count it.
**Tool:** Claude Code (Opus)
**Used for:** `glasshouse/attack.py`, the `POST /attack` route in `api.py`, `tests/test_attack.py`, and the "Try to break it" tab in `web/index.html`. `guard.py`, `disclosure.py`, the router and the session handling are unchanged; the 171 existing tests still pass.
- **Every question was checked against the data before the code was written.** A probe ran the six steps on the real release through both paths, the no-key router and the live gpt-5.4 deployment. Both gave the same outcomes: 382 answered; the narrowed question refused, naming step 1; the 18-29 group suppressed; 241 men answered and the same total by age band refused; "smokers" refused by name; and 380 released when step 2 was asked again in a second fresh session. The live model words the step 5 refusal differently ("Not available: smokers"), so the check is that the refusal names the word, not that it matches a fixed text.
- **The questions are picked from gold at run time.** The band is the smallest age band with 1 to 9 patients who have diabetes. The step 4 subgroup is the gender whose age bands hide exactly one band. The step 5 word is the first candidate with no entry anywhere in the lexicon. A release without one of these gets a 409 that says which, and nothing runs.
- **Isolation.** Each run makes two guard sessions of its own and never reads a cookie or writes `session_answers`. Tests check both directions. A caller's earlier question does not change the attack's step 1, and the attack does not change what the caller is later refused. The route sets no cookie, and `/session` shows only the caller's own questions.
- **No small number in a refusal.** A test asserts that no lone digit from 0 to 9 appears in any refusal or suppression text on this route, in the earlier question a refusal names, or in the step 6 paragraph. The paragraph was written without step numbers so the same check could cover it.
- **Mutation checks.** Each of these breaks was made on purpose, and its test went red: a "2" leaked into the step 6 paragraph; step 6 marked as expected whatever happened; the attack sharing the caller's guard session (step 1 was then refused).
- **Screenshot review, six rounds at 1280 and 820.**
  - Round 1: headless Chrome's virtual clock ended mid-stream, after step 1.
  - Round 2: virtual time stopped the stream after two lines and froze the arrival animation at zero opacity. Both were tooling faults. They were fixed by a real-time capture script over the DevTools protocol.
  - Round 3, the first full render, found three things: the typed question and the outcome word were too close in weight; at 820, step 4's second trace link wrapped away from its question; and step 5's line began with a lowercase quoted word.
  - Round 4: the screenshot hook opened step 4's answered total rather than the refusal, and "D16" fell at a line end at 1280.
  - Round 5 was clean; the D16 line break was accepted as an ordinary sentence break.
  - Round 6 was clean at both widths, mid-run and with no pipeline run behind the server.

**Rejected / Corrected:**
- The first choice for step 4 was women. Counting gold showed that women with diabetes hide two bands (18-29 has 1, 30-39 has 3), so the guard was protecting two groups together, not "a hidden band". The rule now picks the gender that hides exactly one band, which on this release is men.
- Pacing was first designed in the browser. That would have shown "running" while the server had already finished, so it was moved to the server. Each step goes out no sooner than one second after the one before, and a slower step, such as a live model call, is not held further.
- Two screenshot methods that could not see a streamed response were replaced.

**Level:** `SCAFFOLDED`

# Glasshouse: design, limits, and the AI log

Dumroo Hackathon 2026, Problem 3. Gaurav Bohra, solo.

## Design

Glasshouse loads four synthetic clinical CSVs and answers patient-count questions in English. Three invariants hold it together, each enforced by code rather than by discipline.

**No row disappears.** Bronze stores every column as text with its source file and line, and rejects nothing. Silver either accepts a row or writes it to `silver_quarantine` with the rule that stopped it and the raw row. The run aborts if rows in does not equal rows out plus rows quarantined, at every layer. On the real release: 1,891,032 rows in, 1,889,783 out, 0.07 % removed, all exact duplicates.

**No model produces a number.** The model's only output is a `QuerySpec`, a Pydantic object. A validator checks it against a generated field whitelist before any SQL exists; the compiler binds every value as a parameter; code computes the count. The model cannot write SQL, name a table, or state a figure. With no API key the same `QuerySpec` comes from a deterministic router through the same validator, guard and trace, labelled as such.

**No answer escapes the gate.** A count is released only if it covers at least 10 patients and does not differ from anything already released in the session by one to nine. The guard is bidirectional and covers grouped answers, where a set of cells and their total can expose a hidden cell by subtraction.

17 rules, each mapped to a Kahn et al. (2016) category, each reporting the rows it touched. 203 tests, 171 offline and 32 a live routing evaluation. Two are property tests: the cohort count is invariant under any de-identification key, and completed-years age agrees with date arithmetic at the year boundary. **The answer is 66,** verified three ways: the pipeline, one SQL query against the raw CSVs, and a plain Python scan.

## The feature we were not asked for

The brief asks for a written explanation of how we would handle several queries that together reveal one person, and says the code is optional. We built it.

The idea came from the gap between a dataset being de-identified and being safe. A release can pass every field-level check and still give up an individual to two queries that each look harmless alone. Suppression is a per-query control; the attack lives between queries. So the control has to sit where queries accumulate, which is the session, not the row.

The same thinking produced a second feature nobody asked for. Where a research question has more than one defensible reading, Glasshouse computes the variants and reports whether they land within a meaningful distance of the baseline, without releasing their counts, because the differences between them are themselves small patient groups. It reports the bound and refuses to decide whether the difference matters. That belongs to the researcher. This came from prior work on a clinical cohort where varying a single window definition changed which patients qualified, most of those changes were not clinically meaningful, and the analyst only found out by asking. A tool that hides the spread lies by omission; a tool that calls the difference immaterial oversteps.

## Limits

**The guard's memory is per browser session.** A reload keeps it, because the session lives server-side behind an HttpOnly cookie. A deliberately fresh session does not: cleared cookies, a second browser, a script sending no cookie. We proved this with our own injector and published it rather than quietly closing the easy half. Closing it properly needs a per-analyst budget that persists across sessions, which is differential privacy, which we did not build.

**The no-key router is a lexicon, not a model.** Unusual phrasing is likelier to be refused than answered. It fails closed: any unmappable word produces a refusal naming that word. Earlier versions silently answered a narrower question instead, which is the worst failure a tool like this can have.

**Arithmetic across three or more answers is not caught.** The guard compares pairs. **ALT, AST and alkaline phosphatase still carry two labels for one unit**, documented rather than fixed.

**This is not HIPAA Safe Harbor.** Date shifting is an Expert Determination technique. The per-patient offset derives from a key equivalent to protected data, and is never committed.

## What we left out, and why

Complementary suppression, because agencies warn it is hard to guarantee and it narrows the hidden value rather than protecting it; we extended the overlap guard instead. Multiple agent tools, because each adds a mis-routing surface and accuracy comes from verified queries, not tool count. Synonyms on every semantic field, because current guidance restricts them to domain terms; removing them caused a negation regression the routing evaluation caught. Unit conversion for globulin, where 12,773 rows carry a label contradicting their magnitude: converting by label would corrupt all of them, so they are flagged and left alone.

## AI log

The detailed log is `AI_LOG.md`: 19 entries, each with a mandatory record of what was rejected or corrected.

AI wrote most of this code. The tally is 12 scaffolded, 5 reviewed, 1 generated, 1 not recorded, 0 by hand. That is the honest number and the log does not dress it up.

What matters is what it got wrong. The specification AI produced contained a property test that is false at the February 29 boundary, an age criterion counting year boundaries instead of completed years, synonyms on every field against current guidance, and refusal copy that stated the suppressed count and then offered its own bypass. That last is the sharpest lesson here: the message explaining a privacy control was itself the disclosure channel, and it survived review by the same author who had cited the principle hours earlier. A second reader with no stake in the draft caught it.

Two proposals were rejected outright. One bug was caught by an automated evaluation, ten another way, each recorded with how.

The rule that emerged: a control is not implemented until something has tried to break it and the attempt is written down.

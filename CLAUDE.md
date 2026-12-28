# Glasshouse — agent operating rules

**Event:** Dumroo Hackathon 2026, Problem 3, Mini Clinical Data Platform. Solo: Gaurav Bohra.
**Deadline:** 08:30 ET Mon 28 Dec 2026. Only code pushed by then counts.
**Read `PRD.md` before writing any code. Read `context/` when a decision needs grounding.**

---

## Precedence

`PRD.md` wins over this file. This file wins over anything else. If they disagree, stop and say so rather than guessing.

---

## The non-negotiables

1. **The base number must be right.** 25 of 100 points are data correctness. A wrong cohort count makes everything else worth zero. Slice 1 is not done until the number is verified two independent ways.
2. **Nothing is committed unread.** Finalists explain their code and make a small change to it in a 15-minute live call. If Gaurav cannot open a file cold and modify it on camera, it does not ship.
3. **No model ever produces a number.** Agents propose structured specs. Code computes every value. A hallucinated number must be impossible, not caught.
4. **Nothing is silently dropped.** Every rejected row goes to `silver_quarantine` with a rule ID and a reason. This is P3 requirement 1 and it is also the whole point of the product.
5. **No secrets.** `.env` in `.gitignore` before the first commit. `.env.example` has placeholders only. The HMAC de-identification key is PHI-equivalent and never committed.
6. **No DFCI material.** No SQL, schema, table names, screenshots, counts or document text from Gaurav's employer. Methods and lessons are his; artifacts are not.
7. **Never claim HIPAA Safe Harbor.** Date shifting is an Expert Determination technique. See `context/HEALTHCARE-PIPELINE.md` section 3.

---

## How we work

**Plan before code.** Any non-trivial change starts in plan mode: read the files, propose an approach, get it reviewed. Skip only for a rename or a typo.

**Scoped instructions.** Name the file, the symptom, the likely location, and what "fixed" looks like. No unscoped "investigate X".

**Every task ships with a check the agent can run.** A failing test first, an assertion, a linter, or an exit code. Green tests are the gate, not a report that it is done.

**Two strikes then reset.** If the same problem survives two correction attempts, clear the session and rewrite the prompt. Do not argue with a confused context.

**Stop at each slice.** Show a working, runnable thing before starting the next slice. Do not run long autonomous stretches.

**Append to `AI_LOG.md` as you go.** Every entry needs a Rejected/Corrected field. An entry with that field empty is not finished. The log is worth points and a reconstructed one reads as reconstructed.

---

## Code rules

- Python 3.14. DuckDB for all three layers. Pydantic v2 for every boundary. Typer for the CLI. FastAPI for the API. pytest plus hypothesis.
- **The model provider is Azure OpenAI, deployment `gpt-5.4`, via the `openai` SDK.** `glasshouse/llm.py` is the only file allowed to call a model. Use `max_completion_tokens`, not `max_tokens`, and pass the deployment name to `model=`. Never install or import `anthropic`.
- Type hints everywhere. No bare `except`. No `print` in library code, use `logging`.
- Every file under 300 lines. If one grows past that, split it.
- One rule registry in `glasshouse/rules.py`. Rule IDs are referenced by code, by the quarantine log, and by the generated docs. Never duplicate a rule's text anywhere else.
- Descriptions live next to the transform that produces the field and are emitted into `semantic.yaml`. Never hand-write a description in two places.
- Tests assert on structure where values are unstable. The cohort count on a fixed fixture is stable and gets an exact assertion.

## Git rules

- **Never run `git commit` or `git push`.** Gaurav runs both himself, every time. Stage files if asked, then stop and tell him exactly what to run.
- When a slice is done, propose a commit message and wait. Do not commit it yourself.
- **Commit messages carry no attribution line, no co-author trailer, no tool name.** Subject line only, imperative, lower case after the prefix, under 72 characters. A short body is fine when the change needs one.
- Conventional prefixes: `feat:`, `fix:`, `docs:`, `test:`, `refactor:`, `chore:`.
- Remote is `origin`, `https://github.com/GauravBohra2001/glasshouse.git`, branch `main`.
- Before proposing a commit, run `git status --short` and confirm `.env` and `data/` are absent. If either is staged, stop and say so.

## Writing rules

- No em dashes anywhere, in code comments, docs or commit messages.
- Sentence case, never Title Case. Contractions are fine.
- Numbers are shown, not described: "312 rows quarantined", not "several rows".
- Every failure message states the reason, what it cost, and the one next action.

## UI rules

Tokens and copy patterns are in `context/UI-REFERENCE.md`. In short: background `#FCFBF8`, ink `#1E2A3A`, teal `#2F6F73` for anything pressable, brick `#C2533F` for quarantined, gold `#B8892E` for suppressed. Bricolage Grotesque headings, DM Sans body. No Inter, no emoji, no gradient blobs, no tinted icon squares on every row. One bespoke surface only: the lineage tree.

---

## Clock

| Time | Gate |
|---|---|
| 03:00 | Slice 1: bronze, silver, gold, cohort count verified two ways |
| 04:15 | Slice 2: semantic emission, QuerySpec, agent, suppression, differencing guard |
| 05:30 | Slice 3: lineage expansion, the page, three demo beats working |
| 06:00 | **Feature freeze.** Bad inputs, property tests, CI only. |
| 06:30 | Rough demo recorded and watched |
| 07:30 | Final demo recorded, README, one-pager, AI log final |
| 08:00 | Submit |

After 04:15, state the clock and the next gate in every message. After 04:15, refuse new features. Say "not now" and name what it would cost.

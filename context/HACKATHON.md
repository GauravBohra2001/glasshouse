# Dumroo Hackathon 2026 — Running Context

**Purpose:** single source of truth for this event. Every decision, fact and correction lands here. Read this first in any new session.

**Last updated:** Dec 27, 2026, 1:05 PM ET

---

## Clock

| | |
|---|---|
| Start | Dec 27, 7:00 PM IST = **8:30 AM ET** |
| End | Dec 28, 7:00 PM IST = **8:30 AM ET Monday** |
| Duration | 24 hours |
| Early bonus ends | hour 20 ≈ **4:30 AM ET Monday** |
| Registration ID | 2b7dd44f-13fe-49cc-bbcc-5ac8b4db6ca6 |

Source: the IST times printed on all three problem PDFs, cross-checked against the site countdown.

---

## Format

- Solo or team: not stated on the material reviewed so far. **Open question.**
- Online, 24 hours, any stack, any model.
- Pick **one** of three problems at kickoff.
- Submit via the event site ("Submit project"). Only code pushed by the end time counts.
- **Top 10 get a direct internship opportunity** at Dumroo.
- **Final round: finalists explain their code, and make a small change to it, during a 15-minute live call.** Problem 3 adds: answer a new research question live.

---

## Dumroo

| | |
|---|---|
| Founded | 2024 |
| HQ | New Jersey |
| Sector | K-12 edtech, AI |
| CEO | Alok Rai |
| Co-founder / CMO | Savya Rai (also co-founder, Sunshine Education LLC NJ, since 2018) |
| Team size | ~13 |
| 2025 revenue | ~$1.4M |
| Valuation | ~$4.3M, self-funded, no outside investment |
| Trademark | "DUMROO.AI AI ECOSYSTEM FOR EDUCATION" (filed) |
| Open role | Junior-Midlevel Developer: "software components, data pipelines, and machine learning features" |

Product: teacher lesson creation, real-time read on student understanding, adaptive recommendations, admin dashboards.

**Reads (inference, not fact):**
- None of the three problems is edtech. A 13-person self-funded company is not running a trading backtest for product R&D. This is a hiring screen, so correctness and code quality beat product storytelling.
- Their open role names data pipelines explicitly. Problem 3 is a data pipeline.
- "Internship opportunity" is not an offer. 13 people, no outside capital.

**Could not verify:** dumroo.ai returns a JavaScript shell with no body text, so nothing here comes from the company's own site. No coverage of this specific hackathon was found anywhere on the web.

---

## Rubric (identical across all three problems)

| Pts | P1 Trading | P2 Agent Network | P3 Clinical Data |
|---|---|---|---|
| 25 | Decision system and factors, with reasons | Agent teamwork and discovery | Data correctness, ingestion to query |
| 25 | Backtest quality | Trust and safety, incl. 3 attacks | Privacy and safety, incl. bad-input tests |
| 20 | Code quality | Code quality | Code quality |
| 15 | Risk management | Original thinking in design | Original thinking in design |
| 15 | Demo and explanation, incl. AI log | Demo and explanation, incl. AI log | Demo and explanation, incl. AI log |

**Common to all three:**
- "A smaller system that works beats a bigger one that doesn't."
- "Tell us what you left out and why."
- Bonuses add **zero** points, they only break ties between close entries.
- One-pager required: design, limits, what was left out and why, and the AI log.
- Short demo required.
- Working code with setup instructions.
- No passwords or API keys in the submission.

**No criterion rewards scope.** Breadth is not scored anywhere.

---

## The three problems

### P1 · 5-Factor Trading Decision System
Five factors of your choice → buy / sell / stay out, with a reason per trade. One product, one market, 2+ years daily data, **sourced yourself (no dataset supplied)**. Entry, exit, position-size rules. Profit target plus max loss per trade and overall. Backtest including trading costs, with held-out data for a final test.
Deliverables: code, backtest report (profit by period, win rate, largest drawdown, results vs targets), demo, one-pager.
Rules: historical or simulated data only, no real money. Missing the profit target costs nothing if testing is honest.
Bonus: one factor of your own or from an unusual data source.

### P2 · Social Network for AI Agents
Agent profiles (capabilities, owner, permissions). Discovery without a human choosing. Three agents complete one real task together, task of your choice. Reputation that rises and falls, with an argument for why cheating is hard. Human oversight: see what agents did and why, stop them at any time.
**Three attacks, the same for every entry, each runnable by the judges:** impersonation, fake reviews, bad work. For each: what was attempted, how the network responded, what happened to the attacker's reputation. **An attack that succeeds must be reported as such. An honest failure scores better than a hidden one.**
Rules: test accounts and made-up data only. Agents must not contact real people, spend real money, or post to public sites.

### P3 · Mini Clinical Data Platform
Pipeline: raw synthetic patient records → one clean private dataset researchers can query.

**The research question:** how many patients aged 18+ when they started metformin, with type 2 diabetes, had at least one HbA1c above 5.7% taken after their first metformin date?
- Type 2 diabetes = "Diabetes", SNOMED 44054006, any date
- First metformin date = earliest START across all metformin rows
- HbA1c counts only if taken on a **later calendar day** than that date
- Use calendar dates as written

**Data:** 45 MB zip, no account needed, unzips to ~340 MB `coherent-clinical-data-csv`. Source: Coherent Data Set, MITRE, CC BY 4.0.

| File | Rows | Holds |
|---|---|---|
| patients.csv | 3,539 | name, birth date, address, ID numbers |
| conditions.csv | 35,874 | diagnoses, SNOMED codes, start/stop dates |
| medications.csv | 371,210 | prescriptions, RxNorm codes, drug names, start/stop times |
| observations.csv | 1,480,409 | lab results, LOINC codes, values, units |

Join: `PATIENT` in the other three = `Id` in patients.csv. HbA1c = LOINC 4548-4, in %.
Known traps, stated in the brief: some files store dates and others full timestamps; some rows are repeated; some fields are blank. You decide how to handle each and explain why.

**Eight requirements:** reusable pipeline (data folder as an option, no hardcoded IDs or answers, must run on another folder with the same layout) · ingestion with every rejected row recorded with a reason · normalization (one date format, generic drug names, one unit per test, handle duplicates and blanks, confirm every record belongs to a known patient, report how many rows each rule affected) · privacy (names, addresses and all IDs including patient IDs replaced with stable fake IDs) · query API (counts by diagnosis, lab value or drug, refuse counts under 10, written answer on correlated queries, **coding that part not required**) · date shifting (same offset per patient across all four files, answer must not change) · at least three bad inputs of your own with the pipeline's response shown · one original feature.
Rules: don't upload the data. One command runs the pipeline on any folder with the same layout.

---

## Decisions

| # | Date | Decision | Reasoning |
|---|---|---|---|
| D1 | Dec 27 | Chat for research and selection, Claude Code in VS Code for the build | Relaying prompts by hand is lossy and drifts; Claude Code reads the repo directly |
| D2 | Dec 27 | Start the AI log at hour 4, not at the end | It is inside a 15-point criterion and a reconstructed log reads as reconstructed |
| D3 | | Problem selected: | |

## Corrections

| # | What was claimed | What is true | Cause |
|---|---|---|---|
| C1 | Tea Party's repo leaked a secret in a committed `.env` | `.env` holds two public config lines and says so in its header; secrets live in uncommitted `.env.local` | Pattern-matched "`.env` in git" to "leaked key" and asserted it without opening a two-line file. Rule: if a claim changes what we do, read the source first or don't make the claim. |

---

## Open questions

- Is this solo or team? Not stated in anything reviewed so far.
- Is there a Discord, kickoff call, or rules page beyond the three PDFs?
- What does the submission form actually ask for?
- Does "short demo" mean a video, a live walkthrough, or either? No length given.

---

## Hard constraints

- No passwords or API keys in the submission. `.env` gitignored before the first commit.
- Only code pushed by 8:30 AM ET Monday counts.
- Every file must be one Gaurav can open cold and modify live on a 15-minute call.
- P2: no contact with real people, no real money, no posting to public sites.
- P3: never use real patient data, don't upload the provided data.

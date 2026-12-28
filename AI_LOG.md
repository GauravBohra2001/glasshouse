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
**Time:**
**Tool:**
**Used for:**
**Rejected / Corrected:**
**Level:**

### E3 ·
**Time:**
**Tool:**
**Used for:**
**Rejected / Corrected:**
**Level:**

---

## Running tally (fill at freeze)

- Files generated and shipped largely as written:
- Files scaffolded then substantially rewritten:
- Files hand-written:
- Agent proposals rejected outright:
- Bugs the agent introduced that tests caught:
- Bugs the agent introduced that tests missed, and how they were found:

---

## The one-pager paragraph (draft at freeze, from the entries above)

Three things to land, in this order:

1. **What AI was genuinely good at here**, named specifically, not as praise.
2. **The single worst thing it got wrong**, with the consequence it would have had if it shipped.
3. **The decision it was overruled on**, and the reasoning. This is the strongest sentence in the whole submission, because it is the one a vibe-coded entry cannot write.

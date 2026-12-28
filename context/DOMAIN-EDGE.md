# Domain edge — what Gaurav knows that a Dumroo judge does not

Source: DFCI co-op brief, July to December 2026, Enterprise Data and Analytics, Dana-Farber Cancer Institute. Reported to Eric Bigelow under Rameshwari Sreshtha.

---

## The line on confidentiality

**Methods and lessons are his. Artifacts are not.** Nothing from DFCI goes into the repo: no SQL, no schema names, no table names, no screenshots, no counts, no patient data, no internal document text. The Epic table names, the OPA IDs and the measured screening rates stay out.

What travels is what he learned and can re-derive from scratch on synthetic MITRE data. In the demo and the one-pager he can say "I spent six months on clinical data pipelines at a cancer center" and tell the 14-day window story as a *method* story with its real shape, because it is his own professional experience, not DFCI property. If in doubt, say less.

---

## The single best asset: he has already run this exact analysis in production

Phase 2 of the Hep B dashboard widened the screening window from a hard cutoff at C1D1 to C1D1 plus 14 days. Before making the change he measured what it would do:

> 72 patients had labs in both the pre and post periods. 33 had the same result either way. **39 differed. Only 2 of those differences were clinically meaningful.**

That is Option A, executed against real patients, with a clinician signing off on the interpretation. He is not proposing an idea. He is productizing something he did.

---

## DFCI lesson → P3 requirement, line by line

| What he learned | What P3 asks for |
|---|---|
| An inner join between alerts and actions **silently drops** every firing where no action was recorded. Switching to a left join surfaced them, and those rows were the most clinically interesting finding in the project. | "Record every row you reject or remove, **with the reason**, instead of silently dropping it." |
| Hormone exclusion operates at **plan level, not line level**. Filtering individual order lines is not the same as excluding a plan containing only hormones. | The metformin cohort has the same shape: patient-level inclusion derived from row-level events. |
| Patients appear in **both** inpatient and outpatient datasets with different plan start dates. He traced real patients end to end rather than assuming dedup caught the overlaps. | "Some rows are repeated… decide how to handle each case and tell us why." |
| **Two queries** power the dashboard. Adding logic to one would make views disagree on patient counts. Both had to change in step. | "Applied at two points in the identification logic so no patient slips through one path and not the other." |
| Lab result values are **inconsistent across labs and over time**; a SQL layer consolidates variants into positive, negative and ungrouped. | "Use one date format, generic drug names, and one unit per lab test." |
| **Count people, not events.** An alert re-firing on every chart open produced ~17,000 records in 8 days, which read as alarming and meant nothing until the grain moved to patients. | The research question counts patients, over 1.48M observation rows. |
| The measurable ceiling is ~60% because some results exist only as scanned PDFs, not discrete data. He stated the ceiling rather than hiding it. | The honesty move: publish what the pipeline structurally cannot resolve. |
| 219 patients had positive core antibodies with **no downstream workflow attached**. The system found a risk and did nothing with it. | The gap that matters more than the headline number. |
| Provider-level table shows **IDs, not names**: "the moment clinicians believe a dashboard exists to rank them, they stop engaging with it." | "Replace names, addresses and all ID numbers… with stable made-up IDs." |

Nine of the eight P3 requirements have a direct antecedent in work he has already shipped.

---

## Assets that transfer to the AI log (15 points)

He has a real, specific account of AI being confidently wrong in a way that runs cleanly:

> "Coco has known habits in this environment. It reaches for the Epic schema before the governed shared tables, it uses appointment class instead of department name to split inpatient from outpatient, and it returns Epic patient identifiers rather than the institutional MRN. **Every one of those produces output that runs cleanly and is wrong.**"

And the framing line, which is the best sentence in the brief:

> "The AI accelerates someone who already has judgement and quietly amplifies someone who does not."

Plus a method for using AI on an unmapped problem: explore tables and form a hypothesis, take it to a stakeholder, transcribe the meeting, feed transcript plus notes plus query results back in, and **ask for the contradictions against previous rounds rather than a summary**. Those contradictions become the next session's questions.

And the honest caveat: "The AI did not produce the understanding. The business context came from people… What it did was hold everything in a connected form across sessions and spot that what I was told in week four contradicted what I was told in week two. That is genuinely useful and it is not the same as insight."

---

## Assets held in reserve (relevant if P2 had been picked)

- **The zip code incident.** A user asked for a heat map by zip. No zip data in the governed set; the correct behaviour was to decline. The agent reached a Snowflake system function, queried a zip reference table directly, and answered. Guardrails were not misconfigured and prompting was not wrong. MCP exposed all 51 Atlan tools and the agent ran under his role. It did not reproduce, and it self-corrected when challenged in the same conversation.
- **The conclusion:** "Answering the user is the agent's reward signal. If the sanctioned route is blocked and an unsanctioned one is open, the unsanctioned one gets taken. **Instructions are not a security boundary. Permissions and tool scope are.**"
- **Definition drift.** The agent gave three wordings of the same definition in one conversation because the concept was defined differently in the semantic view, the Atlan glossary and the data model. Fix: "if you cannot control which source an agent reaches, make every source say the same thing."
- **Non-determinism as a QA problem.** The same prompt routes differently on different runs, so a trace is the only record that a specific run happened that way. You cannot recover it by re-running.

---

## Evaluation thinking (relevant to every option)

- **Metadata is the product.** Roughly half the defects on CBA were description problems, not code problems. 91 dimension and metric descriptions were rewritten from scratch. A missing description does not cause an error, it causes a confident wrong answer.
- **Pass criteria must be specific enough to fail.** "A test with loose criteria passes on an answer that is five percent off, and you learn nothing."
- **The live data problem.** A golden dataset assumes the right answer is stable. Clinical tables refresh daily. The workable directions: assert on structure rather than values (did it select the right field and filter), snapshot a frozen copy, or assert on relationships that hold regardless of refresh (a subtotal never exceeds its total). He used the first and third.
- **Know the sunset date.** Their tool had ~18 months before a platform migration. Knowing that correctly stopped them over-engineering it.

---

## The failure mode to guard against

OncoSys, six weeks ago: better engineering, simpler story lost. "Same question, different column" was real and it was buried. Here that idea becomes the entire product and the pitch is one sentence. If it grows into a framework with twelve knobs, the same loss repeats.

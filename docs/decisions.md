# Decisions

Each entry: context, decision, trade-off, alternatives. Newest last.

---

## D1 · The agent follows the Snowflake Cortex Agent shape

**Context.** Slice 2 had a working agent: one model call, a hand-written JSON schema, a regex fallback. It could not look at a result and decide what to do next, and its instructions were prose inside `agent.py`.

**Decision.** Rebuild it on Pydantic AI in the shape of a Cortex Agent. The spec lives in `agents/glasshouse-agent.yaml`, not in code: `models`, `orchestration.budget` (iterations, seconds, tokens), `instructions.orchestration`, `instructions.response`, `instructions.sample_questions`, and `tools`. Each instruction string carries its own version, and every trace row records the versions that produced it. `QuerySpec` is the type of the tool's argument and of the terminal answer, the same Pydantic model the SQL compiler consumes, so there is no second schema to drift.

**Why the two instruction strings are separate.** Orchestration decides which tool to call, when, and in what order. Response decides wording and tone. They fail differently and are reviewed differently: a routing bug changes a number, a tone bug does not. Orchestration is written as a numbered lookup table (situation, action), not paragraphs, so a reviewer can find the row that fired and a test can assert the table's shape.

**Trade-off.** One more dependency (`pydantic-ai-slim[openai]==2.84.0`, pinned; the dry run showed 11 new packages and no change to anything installed). Pydantic AI checks for updates over the network once a day unless `PYDANTIC_AI_NO_VERSION_CHECK` is set; `glasshouse/__init__.py` sets it.

**Alternatives.** Keep the hand-rolled single call (no loop, no clarify). Write a loop by hand (more code to explain live, no structured union outputs).

---

## D2 · One tool only

**Decision.** The agent has exactly one tool, `run_query(spec: QuerySpec)`. `agent_spec.py` rejects a spec with any other number of tools.

**Why.** Every extra tool is another option the model can pick wrongly. Extra tools add noise to the context and increase mis-routing, and this agent has one job: turn a question into a patient count. Splitting the work across subagents would help ownership and scale, not accuracy: it adds hand-offs where a question can be misread twice. The tool description states when **not** to use it as plainly as when to use it, because the costly mistakes here are calls that should not happen (a second query to work around suppression, a query for a field that does not exist).

**Trade-off.** Questions that need two different kinds of operation (a count and a lineage expansion) are two requests, not one.

---

## D3 · Three terminal actions, and the model never writes a number

**Decision.** The output type is a union: `answer` (carries the `QuerySpec`), `clarify` (names a cohort), `refuse` (names what is missing). For `answer`, code runs the spec through the guarded query path and inserts the count. For `clarify`, code computes each variant's count through the same path. An output validator rejects digits in the model's optional note. CLAUDE.md non-negotiable 3, "no model ever produces a number", is enforced by type and by validator, not by instruction.

**Alternatives.** A single free-text answer (the model would write the number). Answer only (no way to ask or decline, so the model guesses).

---

## D4 · A bounded loop, and the agent is treated as a potential attacker

**Decision.** At most 3 `run_query` calls, 45 seconds of wall clock and 24,000 tokens per question. After each tool result the model chooses: query again, answer, clarify or refuse. Any budget ends the run with `budget_exhausted`. Every query the agent makes, mid-loop or terminal, and every clarify count passes the same suppression gate and differencing guard as a human query, in the same session. When the guard refuses the agent, it is logged and traced.

**Why.** An agent with an unbounded query budget is itself the differencing attacker: it can ask "type 2 diabetes", then "type 2 diabetes, not aged 18-29", and subtract, without any human intending it. Orchestration rows 9 and 10 forbid re-querying around a suppressed or refused result, and the guard makes that rule hold even if the model ignores it.

---

## D5 · Declared ambiguity is answered by conditional disclosure

**Context.** CH-001 declares three variants in its `sensitivity` block, and the pipeline computes all three (66, 68 and 70 on the real data). Released together, they would tell the user exactly how many patients have an HbA1c of exactly 5.7, and how many have one on the metformin day itself: the differencing disclosure the guard exists to stop. An earlier version (Slice 2.5) listed every variant and let the guard withhold the ones it refused. That was safe but read as a malfunction.

**Decision.** When a question maps to a cohort with variants and names none, the agent never guesses. Code enforces it twice: `run_query` returns `ambiguous` instead of a count, and the output validator rejects an `answer` on an ambiguous cohort. The agent chooses `clarify`, and `disclosure.py` then decides what to release, from the computed patient sets:

1. The baseline is released through the usual suppression gate and guard.
2. Every other variant is computed inside the boundary, and its patient set is compared with the baseline's.
3. A variant whose set differs from the baseline's by `MIN_CELL` or more is put through the guard against every count already released in the session, and released if it passes.
4. A variant within `MIN_CELL` of the baseline is never released. The reply says it exists, names the rule it varies (the `varies` text in the cohort YAML, or one derived from its override), and says it lands within `MIN_CELL` patients of the baseline. It never gives the difference.
5. If another variant was released, the definitional choice matters, so the reply asks which is meant and lists every released count. If only the baseline was released, the reply is an answer.

On CH-001 today:

> 66 patients, baseline definition. Two other defensible readings exist, one varying the 5.7 % boundary and one varying the same-day rule, both landing within 10 patients of the baseline. Whether that difference matters for your analysis is a judgement we do not make for you.

Nothing in the code names CH-001. `tests/test_disclosure.py` covers every branch with synthetic cohorts:
- one whose variants are all 25 or more patients apart, where all three are released;
- one whose variants are all within 10, where only the baseline is released;
- one whose baseline is blocked by an earlier answer, where nothing is released;
- one where a far variant is still withheld because it sits within 10 of an earlier answer in the session.

The trace records each withheld variant as "within 10 patients of the baseline", with no count and no difference.

**Trade-off.** The variant counts are computed and compared even when they are not released. That stays inside the boundary, like any query the guard refuses. The reply reports the bound and stops there. An earlier wording said the choice "does not materially change this answer", which treated the disclosure threshold as a test of materiality. `MIN_CELL` says what is safe to release, not what matters to an analysis, so that judgement stays with the researcher.

---

## D6 · Verified queries

**Decision.** `agents/verified_queries.yaml` holds 16 question-to-QuerySpec pairs, emitted into `semantic.yaml` as `verified_queries` after every spec is validated against the whitelist. They cover the demo questions and the frequent ones: the research question, its three variants, negation, grouping, the guard's demo pair. They are matched to a new question by similarity (token Jaccard plus character ratio). The three nearest go to the model as few-shot examples. With no key, the rule-based router uses a verified spec directly at similarity 0.9 or above.

**What they are for.** They exist to cut latency and cover special cases (one call instead of a retry, the cohort and its variants), not to compensate for an incomplete model. The routing eval checks the router *with the verified lookup switched off*, and the live eval leaves each question's own example out, so neither passes just by matching its own entry.

---

## D7 · Synonyms only for domain terms

**Decision.** The semantic layer keeps synonyms only where a model is unlikely to know the mapping: HbA1c (LOINC 4548-4), metformin (RxNorm 860975), type 2 diabetes (SNOMED 44054006), and the names of the three code systems on the code fields. Every general synonym ("sex", "women", "deceased") was removed.

**Source (proven).** Snowflake's current guidance for semantic views is to avoid synonyms unless the terms are unique or industry-specific, because synonyms typically consume tokens without meaningful accuracy improvement, and auto-generated synonyms often reduce semantic view quality ([Best practices for modeling semantic views](https://docs.snowflake.com/en/user-guide/views-semantic/best-practices-modeling); the [Semantic Studio](https://docs.snowflake.com/en/user-guide/views-semantic/editor) docs say the same about adding synonyms by hand). Third-party practitioner guides disagree and still recommend broad synonym lists. We followed the vendor.

**What it cost.** The change introduced a regression: the router's negation depended on the general "aged 18-29" synonym, so "not aged 18-29" was read as "aged 18-29". The routing eval (D10) caught it on its first run, before any commit, and the negation pattern was fixed. The no-key router keeps a small parser lexicon in `router.py` ("women" to F, "married" to M). It is parsing code, not a semantic-layer synonym, and it is never sent to a model.

---

## D8 · The no-key path is a model too

**Decision.** With no key, the agent runs on a Pydantic AI `FunctionModel` driven by `router.py`. It plays the orchestration table with no network: route, call `run_query` once, then act on the tool's status. The no-key path therefore uses the same loop, tool, guard and trace as the AI path, and the judges can run all of it. Tests use `FunctionModel` the same way to script loops: budgets, a guard refusal mid-loop, malformed outputs.

---

## D9 · The trace is the execution record

**Decision.** Every run gets a `run_id` and one `trace` row per step: tool, QuerySpec, compiled SQL, rows returned, suppression result, guard decision, released value, terminal action, instruction versions. It is the record of what executed, never narration written by the model. `POST /ask` returns the `run_id`. `GET /trace/{run_id}` returns the rows. `released_value` is written only for counts that passed both gates; no suppressed count and no symmetric-difference size exists anywhere to be written. A test replays a trace: each spec recompiles to the stored SQL and reproduces the stored count.

---

## D10 · The routing eval is the regression suite for the instructions

**Decision.** `tests/test_routing_eval.py` runs offline on every commit (router and fallback agent: every verified question, plus three out-of-scope questions that must refuse). With `GLASSHOUSE_LIVE_EVAL=1` it runs the same against Azure OpenAI. On 28 Dec the live run passed 16 of 16 verified questions, each with its own example held out, and refused 3 of 3 out-of-scope questions, in 34 seconds. Its first offline run caught a real regression: removing the "aged 18-29" synonym had broken negation in the router.

---

## D11 · Grouped answers are guarded by query-set overlap, not complementary suppression

**Context.** "How many patients have type 2 diabetes" releases 382. The same question by age band hides one band and shows the rest, which add up to 380, so the hidden band is 2 by subtraction. Every number passed on its own, and the guard compared single cells only, so it missed the sum.

**Decision.** The sum of a grouped answer's cells is treated as one more released number. Before an answer is released, it is compared with every earlier answer in the session. If a count covers all the patients behind a sum and is larger by 1 to `MIN_CELL - 1`, the whole answer is refused and the refusal names the earlier question. The check runs in both orders, because asking by age band first and for the total second gives the same subtraction. It also covers two grouped answers: by gender (nothing hidden, so its cells add up to the total) and then by age band.

**Rejected: complementary suppression**, which hides a second group so the first cannot be found by subtraction.
- It is hard to get right. The Federal Committee on Statistical Methodology says of choosing the extra cells by hand that in all but the simplest cases "it is difficult to guarantee that the result provides adequate protection", and shows a table with two or more cells hidden in every row and column that still gives one of them away exactly. The agencies that use it choose and audit the cells with linear programming.
- It narrows the hidden value rather than protecting it. The total still gives the sum of the two hidden groups, so each one is known to lie between 0 and that sum.
- It hides a group that was safe to show.

**Trade-off.** The user loses a whole grouped answer rather than one more cell, and which answer is refused depends on which was asked first. In a new session the grouped answer is released.

**Limit.** The guard compares two answers at a time. Arithmetic across three or more answers is still open.

**Source.** Statistical Policy Working Paper 22, second version, 2005, section D.3.a, pages 16 to 17, and chapter IV, section B.2: https://apps.bea.gov/icsp/fcsm/assets/docs/SPWP22_rev.pdf (read 28 Dec 2026).

---

## D12 · `web/index.html` is exempt from the 300-line rule

**Decision.** `web/index.html` is 543 lines, over the 300-line limit in `CLAUDE.md`. A single file with no build step was a hard requirement for the page, so its markup, styles and script cannot be split. The rule is waived for that file only. Every other file stays under 300 lines.

---

## D13 · The rule-based router fails closed

**Context.** The no-key router matched what it could and ignored the rest, so a word it could not map silently narrowed or changed the question. An offline probe on 28 Dec found 4 of 12 loosely worded questions answered wrongly with no warning ("how many smokers have type 2 diabetes" returned the plain diabetes count), and one false refusal ("how many diabetic patients"). Two more were found while fixing it: "how many patients without type 2 diabetes" returned the count of patients *with* it, and "type 2 diabetes and hypertension" returned an OR. The routing eval missed all of them because it used verified wording only.

**Decision.** Every word must be accounted for: a whitelisted field or value, a declared cohort's vocabulary (`router_vocabulary` in the cohort YAML), or a function word. Anything left over is a refusal that names it. Negated or combined diagnoses, drugs and labs are refused, because filters on one grain share a row; `query.validate` refuses two codes on one grain for the AI path too. Age bands accept their plain forms ("aged 40 to 49", "in their 40s"); an age that is not a band boundary ("over 65") is refused, never rounded to a nearby band. A question matching a declared cohort uses the cohort and never rebuilds it from filters (orchestration row 5).

**Eval.** The routing eval gained a loose-wording section: 13 paraphrases covering the five original failures, the two found later, four that must refuse and three research-question paraphrases that must reach CH-001. Before: 2 of 11 on the no-key path (the two found later were not yet in it), 11 of 11 live. After: 13 of 13 on both paths. Removing the leftover check turns 6 of the 13 red.

**Trade-off.** The no-key path now refuses some questions a person would find clear ("how many patients started insulin" refuses on "insulin" unless the drug's label matches). A refusal that names the word is recoverable; a silently wrong count is not. The AI path does not have this rigidity.

---

## D14 · Unit labels are normalized only where the code defines the unit

**Context.** P3 asks for one unit per test. Two codes carry two unit labels. eGFR (LOINC 33914-3) appears as `mL/min/{1.73_m2}` on 17,164 rows and `mL/min` on 14,640. Globulin (10834-0) appears as `g/L` on 12,773 rows and `g/dL` on 10.

**Decision.** SR-017 relabels eGFR `mL/min` to `mL/min/{1.73_m2}` and changes no value. The code itself is "Glomerular filtration rate/1.73 sq M.predicted": its values are already per 1.73 m2, so the shorter label is a variant, not a different quantity. After the run every eGFR row carries one unit, and a check against bronze finds 0 changed values. Globulin is deliberately left as it is. Its `g/L` label contradicts values of 2.0 to 3.5, which are g/dL magnitudes (g/L would be 20 to 35), so converting or relabelling by label would corrupt all 12,773 rows. SR-013 flags them instead. A rule may only normalize a unit when the code defines it, never because a label says so.

**Still open.** ALT, AST and alkaline phosphatase (1742-6, 1920-8, 6768-6) carry `U/L` and `[iU]/L`, which are the same unit written two ways. They are not yet collapsed.

---

## D15 · The guard's memory is per browser; a deliberate fresh session is a published limitation

**Context.** PRD section 10 scopes the differencing guard to a session. `ask` without `--session` and `POST /ask` without `session_id` each start a new one. Bad input 5 tested this at query time on the real data. "Type 2 diabetes" and then "type 2 diabetes, not aged 18-29" in one session is refused, and the small group asked directly is suppressed. The second question asked again in a fresh session is **released**, and subtracting it from the first answer isolates a group under 10.

**Decision, part 1: the accidental path is closed.** A browser's session now lives on the server. `POST /ask` without a `session_id` uses an opaque HttpOnly cookie, and the guard's log and the visible thread (`session_answers`, `GET /session`) are keyed by it. A page reload therefore keeps both: the refused question stays refused, and the earlier questions are still on screen. The refusal copy no longer says "start a new session", and the page no longer offers a control for it, because next to a refusal either one hands over the bypass. `tests/test_api_session.py` checks it, and so does a check against the running server: after a reload the second question is refused and the thread comes back.

**Decision, part 2: the deliberate path is published, not defeated.** A cleared cookie, a second browser or a script with no cookie still gets a fresh session, and bad input 5c still gets through that way. It stays in the injector's report and in PRD section 13 as a published limitation. Defeating it needs a **persistent per-analyst query budget**, which is the differential-privacy answer. That in turn needs an analyst identity that outlives a browser, and a budget accounted across every query that analyst ever makes. It is out of scope for this build. A shared log across all sessions would also close it, but it would refuse one analyst because of another's question.

---

## D16 · Access control attaches at one chokepoint, the QuerySpec validator

**Context.** The build has no sign-in. A reviewer will ask who is allowed to ask what.

**Decision.** No authentication is implemented, and that is deliberate. The design answer is that access control has exactly one place to attach. Every patient count passes through `query.validate` before any SQL exists, whichever path the question took: the model, the rule-based router, a script, a lineage expansion, the conditional-disclosure check or the injector's query chain. The callers were checked: `query.run` validates before it compiles (`query.py:208-209`), as do `disclosure.py:23`, `inject_report.py:33-34` and `lineage.py:116` and `:174`. A role attaches at the validator and does two things. It narrows the field whitelist the validator checks against, so a field outside the role simply does not exist for that caller. It raises the suppression floor above `MIN_CELL`, so the size check and the differencing guard refuse more. Nothing else changes: not the pipeline, the semantic layer, the agent, the guard or the page.

**Scope of the claim.** It covers patient counts. The Data quality screen's two routes (`/run`, `/rules/{id}/rows`) count rows, not patients, and do not pass through the validator. A deployment would put them behind the same role at the route.

**What is not built.** Identity, roles, and a per-role floor. The validator takes the whitelist from `semantic.yaml` and the floor from `config.MIN_CELL`; a role would supply both.


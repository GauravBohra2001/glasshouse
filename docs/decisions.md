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

**Why.** An agent with an unbounded query budget is itself the differencing attacker: it can ask "type 2 diabetes", then "type 2 diabetes, not aged 18-29", and subtract, without any human intending it. Orchestration rows 7 and 8 forbid re-querying around a suppressed or refused result, and the guard makes that rule hold even if the model ignores it.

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

> 66 patients, baseline definition. Two other defensible readings exist, one varying the 5.7 % boundary and one varying the same-day rule, both landing within 10 patients of the baseline, so the definitional choice does not materially change this answer.

Nothing in the code names CH-001. `tests/test_disclosure.py` covers every branch with synthetic cohorts:
- one whose variants are all 25 or more patients apart, where all three are released;
- one whose variants are all within 10, where only the baseline is released;
- one whose baseline is blocked by an earlier answer, where nothing is released;
- one where a far variant is still withheld because it sits within 10 of an earlier answer in the session.

The trace records each withheld variant as "within 10 patients of the baseline", with no count and no difference.

**Trade-off.** The variant counts are computed and compared even when they are not released. That stays inside the boundary, like any query the guard refuses. The claim "does not materially change this answer" is relative to `MIN_CELL`: a difference below the disclosure threshold is treated as immaterial by definition.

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

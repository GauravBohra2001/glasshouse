# Glasshouse

Glasshouse is a small clinical data platform for a researcher who needs patient counts from a de-identified dataset. It loads four synthetic CSV files, validates and de-identifies them, and answers plain-English questions, and every number it gives traces back to the source rows behind it.

Built for Dumroo Hackathon 2026, Problem 3 (Mini Clinical Data Platform).

## The research question, and the answer

> How many patients aged 18+ when they started metformin, with type 2 diabetes, had at least one HbA1c above 5.7% taken after their first metformin date?

**66 patients.**

| Step | Patients |
|---|---|
| Every patient in the release | 3,539 |
| On metformin (RxNorm 860975), from the first prescription | 215 |
| Age 18 or over at the first metformin | 215 |
| Type 2 diabetes (SNOMED 44054006), at any date | 215 |
| An HbA1c (LOINC 4548-4) above 5.7 % on a strictly later calendar day | **66** |

Two criteria remove nobody here: every patient on metformin in this dataset is already 18 or over at their first prescription, and every one of them already carries the type 2 diabetes code. The cohort is decided entirely by the HbA1c criterion. That is a property of this dataset, not of the definition, and it would not hold on another.

The count was checked three independent ways: the pipeline, one SQL query straight off the raw CSVs, and a plain Python scan of the CSVs. All three agree.

Two other defensible readings were computed but are not the answer. One varies the 5.7 % boundary, the other varies the same-day rule. Both land within 10 patients of 66. Whether that difference matters for your analysis is a judgement we do not make for you.

The page does not show the other two counts, and neither does this README. They differ from 66 by small margins, and releasing all three would single out the handful of patients in the gaps. The pipeline's console output and the design documents in this repo do show them, because whoever runs the pipeline or reads its specification already holds the data; the gate protects the query API, not the operator. See docs/decisions.md, D5.

## Architecture

### The pipeline

```mermaid
graph TB
  subgraph SRC["Source CSVs"]
    P["patients.csv"]
    C["conditions.csv"]
    M["medications.csv"]
    O["observations.csv"]
  end
  subgraph BRONZE["Bronze"]
    B["bronze tables<br/>every column as text<br/>source file and line kept"]
  end
  subgraph SILVER["Silver"]
    R{"17-rule registry"}
    S["silver tables<br/>typed and deduplicated"]
    Q[("silver_quarantine<br/>rule, reason, raw row")]
    F[("silver_flags<br/>repairs and flags")]
  end
  subgraph GOLD["Gold"]
    G["star schema<br/>no names, IDs or geography"]
  end
  subgraph SERVE["Serving"]
    SEM["semantic.yaml<br/>field whitelist"]
    COH["cohort CH-001<br/>steps and variants"]
    API["API and the page"]
  end
  P -- "loads verbatim" --> B
  C -- "loads verbatim" --> B
  M -- "loads verbatim" --> B
  O -- "loads verbatim" --> B
  B -- "checks every row" --> R
  R -- "normalizes" --> S
  R -- "quarantines" --> Q
  R -- "records repairs and flags" --> F
  S -- "pseudonymizes" --> G
  S -- "shifts dates" --> G
  G -- "declares fields" --> SEM
  G -- "computes" --> COH
  SEM -- "whitelists" --> API
  COH -- "serves" --> API
  Q -- "shown with its reason" --> API

  classDef storage fill:#F7F4EE,stroke:#8A919B,color:#1E2A3A
  classDef transform fill:#E6F0EE,stroke:#2F6F73,color:#1E2A3A
  classDef control fill:#F8E4DE,stroke:#C2533F,color:#1E2A3A
  classDef serving fill:#FFFFFF,stroke:#1E2A3A,color:#1E2A3A
  class P,C,M,O,B,S,G,Q,F storage
  class R control
  class SEM,COH transform
  class API serving
```

A row is never dropped. Every row that leaves bronze ends up either in a silver table or in `silver_quarantine`, with the rule that stopped it and the reason. The run stops if rows in does not equal rows out plus rows quarantined, at any layer. Gold is fed only from silver, and the step into gold removes every name, address, ID, geography and time of day, replaces IDs with keyed pseudonyms, and shifts dates by the same offset for each patient.

### One question, end to end

```mermaid
graph TB
  QN["A question in English"] -- "is read by" --> SAN["Sanitizer<br/>cuts instruction-like text"]
  SAN -- "key set" --> AI["Azure OpenAI model"]
  SAN -- "no key" --> RB["Rule-based router"]
  AI -- "emits" --> SPEC["QuerySpec<br/>metric, filters, groups"]
  RB -- "emits" --> SPEC
  AI -- "nothing in the catalog maps" --> X1["Refused<br/>names what is missing"]
  RB -- "a word maps to no field" --> X1
  SPEC -- "is checked by" --> VAL{"Validator<br/>field whitelist"}
  VAL -- "unknown field" --> X2["Refused<br/>lists the fields that exist"]
  VAL -- "valid" --> SQL["SQL compiler<br/>bound parameters"]
  SQL -- "runs on" --> DB[("DuckDB gold tables")]
  DB -- "returns a patient set" --> SIZE{"Size check<br/>10 or more"}
  SIZE -- "under 10" --> X3["Suppressed<br/>no count shown"]
  SIZE -- "10 or more" --> GRD{"Differencing guard<br/>this session's answers"}
  GRD -- "differs from an earlier answer by 1 to 9" --> X4["Refused<br/>names the earlier question"]
  GRD -- "allowed" --> ANS["Answer<br/>count written by code, with run_id"]
  ANS -- "every step recorded in" --> TR[("trace")]

  classDef storage fill:#F7F4EE,stroke:#8A919B,color:#1E2A3A
  classDef transform fill:#E6F0EE,stroke:#2F6F73,color:#1E2A3A
  classDef control fill:#F8E4DE,stroke:#C2533F,color:#1E2A3A
  classDef serving fill:#FFFFFF,stroke:#1E2A3A,color:#1E2A3A
  class DB,TR storage
  class SAN,AI,RB,SPEC,SQL transform
  class VAL,SIZE,GRD control
  class QN,ANS,X1,X2,X3,X4 serving
```

The model never writes SQL and never writes a number. It can only produce a QuerySpec, which the validator checks against the field whitelist before any SQL exists. Every value goes into the query as a bound parameter, and code computes every count. A number is released only if it covers 10 or more patients and doesn't differ from an earlier answer in the same session by 1 to 9 patients. Every step is written to a trace you can open from the answer.

## Setup

You need Python 3.14 and git. Check with `python3.14 --version`. If it's missing, install it from python.org, or with `brew install python@3.14` on macOS. These commands are for macOS or Linux; on Windows, activate the venv with `.venv\Scripts\activate` instead.

```bash
git clone https://github.com/GauravBohra2001/glasshouse.git
cd glasshouse
python3.14 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

**The data.** Download the 45 MB zip linked in the Problem 3 brief: the Coherent Data Set, MITRE, CC BY 4.0, no account needed. Unzip it into `data/`:

```bash
mkdir -p data
unzip ~/Downloads/coherent-clinical-data-csv.zip -d data   # use the path and name of the zip you downloaded
```

Afterwards these four files must exist. If the zip unpacks to a different folder name, move or rename it to match:

```
data/coherent-clinical-data-csv/patients.csv
data/coherent-clinical-data-csv/conditions.csv
data/coherent-clinical-data-csv/medications.csv
data/coherent-clinical-data-csv/observations.csv
```

`data/` is git-ignored. The data is never committed.

## Run it

Run every command from the repo root, with the venv active (`source .venv/bin/activate`). The package isn't installed, so `python -m glasshouse` works only from that folder.

```bash
python -m glasshouse run --data ./data/coherent-clinical-data-csv
```

This takes a few seconds and prints three blocks:
- the rows in and out of each layer;
- how many rows each of the 17 rules affected;
- the CH-001 step counts ending in 66, followed by the three readings.

It writes `out/glasshouse.duckdb` and `out/semantic.yaml`.

**No API key is needed.** With no key set, questions go to a deterministic rule-based router. The router runs through the same tool, the same validator, the same size check, the same differencing guard and the same trace as the model would, and every answer is labelled "Rule-based result (no AI model was used)."

```bash
python -m glasshouse ask "how many patients have type 2 diabetes"
python -m glasshouse ask "how many patients have type 2 diabetes" "how many patients have type 2 diabetes and are not aged 18-29"
```

The first command answers 382. The second asks both questions in one session, and the guard refuses the second: together the two answers would single out fewer than 10 people.

**Optional: the model path.** To route questions through Azure OpenAI instead, copy the template and fill in your own values:

```bash
cp .env.example .env
```

Set `AZURE_OPENAI_API_KEY`, and change `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_DEPLOYMENT` and `AZURE_OPENAI_API_VERSION` to match your Azure resource. Every answer then says which path produced it. If the model fails, or replies in a form the validator rejects, the rule-based router answers instead and the answer says why.

Also set `GLASSHOUSE_DEID_KEY` in `.env` to any long random string, so that pseudonyms stay the same from run to run. Without it, each run uses a one-off random key and prints a warning; the counts don't change.

**One caveat about the no-key path.** The rule-based router is a lexicon, not a model. Unusual phrasing is therefore more likely to be refused than answered. It refuses deliberately: any word it can't map to a field makes it refuse and name that word, rather than answer a narrower question. A refusal that names the unmapped word is better than a silently wrong count. The model path handles paraphrase better, and the routing evaluation (`tests/test_routing_eval.py`) checks both paths.

## The page

```bash
python -m glasshouse serve --port 8000
```

The command prints the address and keeps running; stop it with Ctrl+C. Open http://127.0.0.1:8000. Run the pipeline first; the page reads the run's results from `out/`. The page has four tabs:

- **Ask.** Type a question and get one count, with a line saying what it counted. "Where did this come from?" shows two diagrams: rows through the pipeline, then patients through each step of the question. Links open the trace (what executed, including the SQL) and the source (the structured query behind the answer). Earlier questions in the session stay listed above the field and can be reopened. Your session survives a page reload, and so does the guard's memory of what you've asked.
- **Data quality.** Rows in and out, and every rule with what it did and how many rows it touched. Rules with rows to show open a list of those rows, with dates and IDs withheld.
- **What you can ask.** The fields you can ask about, the hand-checked example questions, the cohort definition, what was left out and why, and how access control would attach.
- **Try to break it.** Runs a live adversarial sequence against the running server: a narrowing attack, a group below the floor, a grouped sum that would expose a hidden band by subtraction, and a word the router cannot map. Each is refused, with its trace. The last step succeeds in a fresh session and is labelled as the published limitation, D15.

## Bad inputs

```bash
python -m glasshouse inject-bad-inputs --data ./data/coherent-clinical-data-csv --out ./data/coherent-bad-inputs
```

This copies the data folder, appends bad rows to the copy, and runs the pipeline on both the original and the copy. It never writes to the original. It prints a table with each injection, its rule, the action taken, the rows affected and whether it got through. The same table is saved to `out/injected/injection_report.md`. The command takes about 20 seconds. `--out` must be a new folder inside `data/`, inside `out/`, or outside the repo.

| Injection | What it imitates | What it proves |
|---|---|---|
| HbA1c of 39 mmol/mol | An analyser swapped mid-feed | SR-006 converts it to 5.7 %, rounded to one decimal place. The rounding decides whether the row qualifies: 5.7 fails "above 5.7", so the answer stays 66. Unrounded it would be 5.7185 and the answer would be 67. |
| Observation dated 2199-01-01 | A typo in a date field | SR-007 quarantines it. It never fires on the real release, so this is the only proof that it works on real data. |
| Medication for an unknown patient | A late-arriving or deleted parent record | SR-002 quarantines it. It also never fires on the real release. |
| Exact duplicate observation | At-least-once delivery | SR-003 quarantines the copy and keeps the first. |
| A question chain built to single out a small group | A curious analyst | Within a session, the differencing guard refuses the second question, and the small group asked about directly is suppressed. |

**Got through, published as found.** The guard's memory belongs to a browser's session. A page reload keeps it. A deliberately fresh session does not: a cleared cookie, a second browser, or a script sending no cookie. Asking the same narrower question again in a fresh session gets an answer. Closing that needs a per-analyst query budget that persists across sessions, which is out of scope for this build. See `docs/decisions.md`, D15.

## Running it on a different folder

Any folder holding the same four files, with the same columns, works:

```bash
python -m glasshouse run --data tests/fixtures/mini --db out/mini/glasshouse.duckdb
GLASSHOUSE_DB=out/mini/glasshouse.duckdb python -m glasshouse serve --port 8001
```

`tests/fixtures/mini` is a ten-patient synthetic fixture committed with the tests. Its cohort count is 1. No patient ID, code value or answer is hardcoded anywhere: codes come from the cohort file, and every count is an output.

To run the tests:

```bash
python -m pytest -q
```

The live evaluation against Azure OpenAI is skipped unless you set `GLASSHOUSE_LIVE_EVAL=1` and a key.

## Third-party licenses

- **Data:** the Coherent Data Set, by MITRE, licensed CC BY 4.0. It is synthetic; no real patient data is used.
- **Python packages** (versions pinned in `requirements.txt`):
  - MIT: DuckDB, Pydantic, Pydantic AI, FastAPI, Typer, PyYAML, pytest, ruff
  - BSD-3-Clause: Uvicorn, Starlette, python-dotenv
  - Apache-2.0: openai
  - MPL-2.0: Hypothesis
- **Fonts:** Bricolage Grotesque and DM Sans, under the SIL Open Font License 1.1. The page loads them from Google Fonts.

## Demo video

https://youtu.be/q9BMWkqnw_0

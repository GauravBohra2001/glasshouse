# Healthcare data pipeline practice — the parts that change Glasshouse

Researched Dec 28 2026. Four areas: data quality frameworks, cohort definition standards, de-identification law, and statistical disclosure control.

---

## 1. Kahn framework — our rule taxonomy, not our invention

Kahn et al (2016) is the harmonized data quality terminology for secondary use of EHR data. Three categories: **conformance** (does the data match its expected form), **completeness** (is anything missing), **plausibility** (is it believable). It is the reference framework used by PCORnet and All of Us, and OHDSI's Data Quality Dashboard is its reference implementation, turning it into thousands of executable pass/fail checks.

Subtypes: conformance splits into value, relational and computational. Completeness into atemporal and temporal. Plausibility into uniqueness, atemporal and temporal.

**Warning:** a common misstatement circulates that "verification = conformance, validation = completeness + plausibility." That is not what the framework says. Do not write it.

### Our rule registry, mapped to Kahn

Corrected on 28 Dec against a full profile of the data. `glasshouse/rules.py` is the source of truth; PRD section 5 carries the full descriptions and the real-data counts.

| ID | Rule | Kahn category | Action |
|---|---|---|---|
| SR-001 | Value does not match its declared format (strict date, timestamp, numeric) | Conformance, value | quarantine |
| SR-002 | PATIENT not present in patients.csv | Conformance, relational | quarantine |
| SR-003 | Exact duplicate row | Plausibility, uniqueness | quarantine |
| SR-004 | Required field blank (explicit list per table) | Completeness, atemporal | quarantine |
| SR-005 | HbA1c outside 2 to 25 %, after SR-006 | Plausibility, atemporal | quarantine |
| SR-006 | HbA1c not in %: mmol/mol converted, rounded to 1 dp, else quarantined | Conformance, value | repair, else quarantine |
| SR-007 | Event before birth or after the run date | Plausibility, temporal | quarantine |
| SR-008 | Patient with no clinical observations | Completeness, atemporal | flag |
| SR-009 | Medication cost does not reconcile with its components | Conformance, computational | flag |
| SR-010 | Event after death | Plausibility, temporal | flag |
| SR-011 | STOP before START | Plausibility, temporal | flag |
| SR-012 | Conflicting values at the same instant | Plausibility, uniqueness | flag |
| SR-013 | Unit label contradicts magnitude | Conformance, value | flag |
| SR-014 | Timestamp normalized to UTC wall clock | Conformance, value | repair |
| SR-015 | Drug name normalized to one generic name per RxNorm code (casing, brand brackets, NDA prefixes) | Conformance, value | repair |
| SR-016 | Sentinel value read as NULL | Conformance, value | repair |
| SR-017 | Unit label normalized to the code's own unit (eGFR) | Conformance, value | repair |

Seven of the eight cells are populated. **Completeness, temporal is empty**: SR-008 was filed there, but "no observations at all" is atemporal. The honest candidate is a living patient with no clinical record since 2020 (194 on the real data); it is not built. SR-009 is the check Gaurav already ran at the Medicare project (TOT_BENES against AGED plus DISABLED, 99.3% match); here it reconciles on 371,210 of 371,210 rows.

**Say in the one-pager:** we implement a focused subset of the Kahn categories. OHDSI's DQD is the full implementation and we are not reproducing it.

---

## 2. OHDSI cohort grammar — name the thing properly

OHDSI defines a cohort as **a set of persons who satisfy one or more inclusion criteria for a duration of time**, and is explicit that **a codeset is not a cohort**. A complete cohort definition specifies **entry, additional eligibility criteria, and exit**.

Dumroo's research question, written in that grammar:

- **Entry event:** first metformin exposure, the earliest START across all metformin rows
- **Inclusion criteria:** age ≥ 18 at entry · type 2 diabetes (SNOMED 44054006) at any date · at least one HbA1c (LOINC 4548-4) above 5.7% on a strictly later calendar day than entry
- **Exit:** **not specified in the brief**

That last line is worth saying out loud. The question as written is an incomplete cohort definition by the standard every observational researcher uses, and the missing exit criterion is one of the things that makes the count arguable.

**Design consequence:** the cohort definition is a versioned, named artifact with a stable ID, the way entries in the OHDSI Phenotype Library are, rather than a SQL string buried in a function. `cohorts/CH-001-metformin-hba1c.yaml`, with its own entry, inclusion and exit sections, and its own description emitted into the semantic layer.

---

## 3. De-identification — the correction

**Date shifting does not satisfy HIPAA Safe Harbor.** It is a recognized technique under the **Expert Determination** method. Safe Harbor requires removing every date element more specific than a year, and grouping ages over 89 as "90 or older."

So a consistent per-patient shift, which is what P3 asks for, is Expert-Determination shaped, not Safe Harbor. Safe Harbor would collapse every date to a year and **make this research question unanswerable**, because the question turns on one date being on a later calendar day than another.

**What Glasshouse must therefore do:**
- Never claim "HIPAA compliant" or "Safe Harbor." Most teams will.
- State the trade-off explicitly: Safe Harbor would destroy the question; we apply a consistent per-patient offset, which preserves intervals and is an Expert Determination technique requiring a documented determination we have not obtained.
- **Treat the offset as PHI.** Anyone holding the per-patient offset can re-identify. The HMAC key is the de-identification secret. The offset table is never an output and the key is never committed.
- Group ages 90 and over if age is ever reported.
- Note the residual risk: a rare diagnosis plus geography can be quasi-unique even after coarsening.

That paragraph is worth more than any feature. It is the kind of thing a judge who works in clinical data notices immediately.

---

## 4. Statistical disclosure control — the written answer, and a feature

P3: *"refuse counts under 10, and explain in writing how you would handle several queries that together reveal one person. You don't need to code that part."*

The attack has a name: the **differencing attack**, also called the tracker attack. An adversary asks for a group, then the same group minus one person, and subtracts. Each query passes the minimum-size rule on its own. Suppressing a small cell while publishing the totals discloses it exactly by subtraction, so **the more visibly you protect a cell, the more precisely you locate it**. Base-size rules alone cannot catch differencing, because every individual view passes.

The named defences, which is what the written answer should contain:

| Control | What it does | Limit |
|---|---|---|
| **Query-set-size control** | Refuse any result under k. Our k = 10. | Necessary, not sufficient. Vulnerable to differencing. |
| **Query-set-overlap control** | Refuse a query whose predicate set overlaps a previous one past a threshold | Degrades usability, needs a session |
| **Complementary suppression** | Suppress extra non-sensitive cells so the protected one cannot be recovered by subtraction | Statistical agencies warn it is hard to guarantee |
| **Auditing** | Log every query per user, refuse one that is compromising in combination | Needs state and grows unboundedly |
| **Noise or rounding** | Perturb the answer, applying the **same** perturbation to the same query set so repeated or averaging attacks cannot cancel it | Biases the answer |
| **Differential privacy** | A formal budget per analyst | Hardest to tune, and the budget eventually runs out |

**The feature of our own:** the brief says coding this is not required. So code it. A query log plus overlap control, in maybe forty lines.

Live demo beat: the judge asks "how many patients with type 2 diabetes," gets 382 (the real-data count, illustrative: it is computed, never written in). Then asks the same thing with one extra narrowing filter, and Glasshouse **refuses**, saying the difference between this query and the previous one would isolate fewer than 10 people. Nobody else will have that, and it exceeds a stated requirement in a way a judge can test in ten seconds.

---

## 5. What Gaurav has already shipped that applies

From **Food Inspections**: medallion bronze/silver/gold, DQX `apply_checks_and_split`, quarantine tables with `quarantine_category` and `quarantine_timestamp`, `change_hash` for SCD2, MERGE upserts, parent/child metadata-driven run logging, Kimball star schema, row-count validation at every boundary.

From **Chinook**: the same layering, plus a source-to-target mapping shipped as an artifact.

From **Medicare churn** (1st place, 563,758 rows, 60 columns, 2013 to 2025):
- **"Nulls are preserved (suppressed values). NOT filled with 0."** He has already handled a real dataset where CMS suppressed small cells, and he knew not to impute them. That is the exact failure mode on the other side of P3's suppression requirement.
- **TOT_BENES ≈ AGED + DISABLED, 99.3% match.** A computational conformance check, by hand, before the framework had a name for it.
- **Temporal train/test split**, 2013 to 2022 train, not random. No leakage.
- **Raw counts correlated above 0.99 with the total, so raw counts are useless and ratios are critical.** Confound found and removed.
- `safe_ratio` for divide-by-zero, `shift(1)` for lags and `shift(-1)` for the target.

SCD2 and `change_hash` do **not** apply here, because the source is a one-shot export with no change feed. Say that in the one-pager rather than adding them for show. Knowing which of your own patterns not to use is a signal.

---

## 6. What this changes in the build

1. Rule IDs carry a Kahn category. The quarantine log groups by it. Seventeen rules, seven of eight cells (completeness, temporal is empty, see section 1).
2. The cohort is a versioned YAML artifact with entry, inclusion and exit sections, and the missing exit criterion is called out.
3. Privacy claims are Expert Determination, never Safe Harbor, and the offset is treated as PHI with the key uncommitted.
4. The differencing guard gets built, not just written, and becomes the feature of our own.

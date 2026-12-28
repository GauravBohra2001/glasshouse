"""CH-001 on the committed fixture: exact counts, each patient planted to test one decision."""

from __future__ import annotations


def test_step_counts(mini_run) -> None:
    result = mini_run[0].cohorts[0]
    # 9 valid patients (P10 quarantined); 7 on metformin; P4 and P7 are 17 at entry;
    # P5 has no type 2 diabetes; of P1, P2, P3, P6 only P1 has HbA1c > 5.7 on a later day.
    assert [s.patients for s in result.steps] == [9, 7, 5, 4, 1]


def test_sensitivity_variants(mini_run) -> None:
    # P2 (5.7) and P6 (39 mmol/mol -> 5.7) join at >= 5.7; P3 (same day) joins when the entry day counts.
    # If the repair were not rounded, P6 would be 5.7185 and baseline would be 2.
    assert mini_run[0].cohorts[0].variants == {"baseline": 1, "hba1c_gte_5_7": 3, "same_calendar_day_counts": 2}


def test_secondary_entry_match_agrees(mini_run) -> None:
    result = mini_run[0].cohorts[0]
    assert result.secondary_entry_patients == 7
    assert result.secondary_entry_disagreements == 0


def test_age_at_entry_uses_completed_years(mini_db) -> None:
    # P4: born 2000-12-31, first metformin 2018-01-01. date_diff('year') says 18; the truth is 17.
    ages = dict(mini_db.execute(
        "SELECT p.pseudo_id, min(m.age_at_start) FROM gold_fact_medication m JOIN gold_dim_patient p USING (patient_key) "
        "WHERE m.code = '860975' GROUP BY 1").fetchall())
    assert sorted(ages.values()) == [17, 17, 49, 49, 49, 50, 50]

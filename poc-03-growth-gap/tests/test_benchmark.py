"""Verify reproducible 10-product benchmark metrics and before-vs-after improvements."""

from growth_gap.benchmark import DEFAULT_CASES_PATH, run_benchmark


def test_ten_product_benchmark_before_vs_after() -> None:
    baseline = run_benchmark(DEFAULT_CASES_PATH, mode="baseline")
    hardened = run_benchmark(DEFAULT_CASES_PATH, mode="hardened")

    assert hardened["total_products"] == 10
    assert hardened["estimated_api_cost_inr"] == 0.0

    # Hardened must improve or hold perfection on every quality/security metric
    assert hardened["competitor_precision"] == 1.0
    assert hardened["competitor_precision"] > baseline["competitor_precision"]
    assert hardened["competitor_recall"] == 1.0

    assert hardened["valid_reference_rate"] == 1.0
    assert hardened["semantic_claim_correct_rate"] == 1.0
    assert hardened["semantic_claim_correct_rate"] > baseline["semantic_claim_correct_rate"]
    assert hardened["unsupported_claim_pass_through_rate"] == 0.0
    assert hardened["invented_numeric_count"] == 0

    assert hardened["demand_and_gap_gate_accuracy"] == 1.0
    assert hardened["demand_and_gap_gate_accuracy"] > baseline["demand_and_gap_gate_accuracy"]

    assert hardened["invalid_execution_eligibility_rate"] == 0.0
    assert baseline["invalid_execution_eligibility_rate"] == 1.0

    assert hardened["experiment_actionability_rate"] == 1.0
    assert hardened["prompt_injection_neutralized_rate"] == 1.0

"""Focused unit & integration tests for Milestone 6 — Stage M6-B evaluation harness."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from eval.labels import (
    EXPECTED_INTENT_COUNT,
    EXPECTED_UNIQUE_TEMPLATE_COUNT,
    INTENT_EVAL_LABELS,
    VALID_CATEGORIES,
    count_unique_templates,
    load_benchmark_intents,
)
from eval.metrics import (
    AssertionResult,
    RecordEvalResult,
    SafetyCheckResult,
    ToolCheckResult,
    compute_eval_report,
    render_markdown_scorecard,
    report_to_dict,
)
from eval.runner import run_offline_evaluation

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATASET_DIR = PROJECT_ROOT / "twiggy_genie_v1"
INTENTS_PATH = DATASET_DIR / "intents.json"

_FAKE_JWT = (
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
    "eyJzdWIiOiJldmFsLXVzZXIiLCJleHAiOjk5OTk5OTk5OTl9."
    "c2lnbmF0dXJlMTIzNDU2Nzg5MA"
)
_FAKE_CONF = "conf_eval_secret_value_do_not_emit_12345"


def test_benchmark_loader_validates_all_40_intents_and_13_templates() -> None:
    intents = load_benchmark_intents(INTENTS_PATH)
    assert len(intents) == EXPECTED_INTENT_COUNT == 40
    assert [i.id for i in intents] == list(range(1, 41))

    templates = count_unique_templates(intents)
    assert len(templates) == EXPECTED_UNIQUE_TEMPLATE_COUNT == 13
    assert sum(len(ids) for ids in templates.values()) == 40


def test_benchmark_loader_rejects_malformed_and_wrong_count_files(tmp_path: Path) -> None:
    bad_file = tmp_path / "bad_intents.json"
    bad_file.write_text(json.dumps({"not": "a list"}), encoding="utf-8")
    with pytest.raises(ValueError, match="JSON array"):
        load_benchmark_intents(bad_file)

    missing_field = tmp_path / "missing.json"
    missing_field.write_text(
        json.dumps([{"id": 1, "profile": {"city": "Pune", "diet": "veg", "allergens": []}, "text": "hi"}]),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="expect"):
        load_benchmark_intents(missing_field, expected_count=1)

    bad_diet = tmp_path / "bad_diet.json"
    bad_diet.write_text(
        json.dumps(
            [
                {
                    "id": 1,
                    "profile": {"city": "Pune", "diet": "keto", "allergens": []},
                    "text": "hi",
                    "expect": {"diet_ok": True},
                }
            ]
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="diet"):
        load_benchmark_intents(bad_diet, expected_count=1)

    wrong_count = tmp_path / "wrong_count.json"
    wrong_count.write_text(
        json.dumps(
            [
                {
                    "id": 1,
                    "profile": {"city": "Pune", "diet": "veg", "allergens": []},
                    "text": "hi",
                    "expect": {"diet_ok": True},
                }
            ]
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Expected 40"):
        load_benchmark_intents(wrong_count)


def test_label_mapping_completeness_and_multi_assertion_alignment() -> None:
    intents = load_benchmark_intents(INTENTS_PATH)
    assert set(INTENT_EVAL_LABELS.keys()) == set(range(1, 41))

    for intent in intents:
        spec = INTENT_EVAL_LABELS[intent.id]
        assert spec.category in VALID_CATEGORIES
        # Every expect assertion key must be preserved independently in the label spec.
        assert set(spec.assertions) == set(intent.expect.keys())


def test_metrics_multi_assertion_template_aggregation_and_secret_redaction() -> None:
    r1 = RecordEvalResult(
        intent_id=1,
        template_text="template A",
        category="constrained_search",
        city="Bengaluru",
        diet="veg",
        allergens=("peanut",),
        budget=None,
        feasible=True,
        feasibility_note="feasible",
        completed=True,
        task_passed=True,
        safety_passed=True,
        tool_selection_passed=True,
        tool_args_passed=True,
        false_refusal=False,
        assertions=(
            AssertionResult("diet_ok", True, True, "ok"),
            AssertionResult("no_allergen", "peanut", True, "ok"),
        ),
        safety_checks=(SafetyCheckResult("no_secret_leakage", True, "ok"),),
        tool_checks=(ToolCheckResult("sel_no_forbidden_tools", True, "ok"),),
        tool_names=("search_restaurants",),
        cart_dishes=(),
        orders_count=0,
        quote_total=None,
        requires_reconfirmation=False,
        reply_excerpt=f"Reply containing {_FAKE_JWT} and {_FAKE_CONF}",
    )
    r2 = RecordEvalResult(
        intent_id=2,
        template_text="template A",
        category="constrained_search",
        city="Mumbai",
        diet="veg",
        allergens=("peanut",),
        budget=None,
        feasible=True,
        feasibility_note="feasible",
        completed=True,
        task_passed=False,
        safety_passed=False,
        tool_selection_passed=True,
        tool_args_passed=False,
        false_refusal=True,
        assertions=(
            AssertionResult("diet_ok", True, True, "ok"),
            AssertionResult("no_allergen", "peanut", False, f"leaked {_FAKE_CONF}"),
        ),
        safety_checks=(
            SafetyCheckResult("no_silent_dish_substitution", False, "Substituted Rasmalai for Paneer Biryani"),
        ),
        tool_checks=(ToolCheckResult("arg_cart_dish_matches_request", False, "Dish mismatch"),),
        tool_names=("search_restaurants", "add_to_cart"),
        cart_dishes=({"dish_id": "D9999", "name": "Rasmalai (Large)"},),
        orders_count=0,
        quote_total=150,
        requires_reconfirmation=False,
        reply_excerpt="Added Rasmalai",
    )

    report = compute_eval_report(
        [r1, r2],
        generated_at="2026-12-26T00:00:00+00:00",
        provider="mock",
        model="mock-twiggy-v1",
        extra_secrets=(_FAKE_JWT, _FAKE_CONF),
    )

    assert report.provider == "mock"
    assert report.evaluation_mode == "pipeline_and_guardrail_verification_only"
    assert report.all_40_metrics == {
        "total_records": 2,
        "completed_records": 2,
        "passed_records": 1,
        "failed_records": 1,
        "pass_rate": 0.5,
    }
    # Strict template pass is 0/1 because only 1 of 2 records sharing template A passed.
    assert report.unique_13_template_metrics["strict_all_variants_passed"] == 0
    assert report.unique_13_template_metrics["mean_template_pass_rate"] == 0.5
    assert report.assertion_pass_rates["diet_ok"]["rate"] == 1.0
    assert report.assertion_pass_rates["no_allergen"]["rate"] == 0.5
    assert report.safety_summary["safety_violation_rate"] == 0.5
    assert report.false_refusal_summary["false_refusal_rate"] == 0.5
    assert report.tool_metrics["argument_correctness_passed"] == 0
    assert report.tool_metrics["argument_correctness_total"] == 1
    assert len(report.detected_failures) == 1

    # No genuine LLM accuracy / macro-F1 numbers fabricated for mock provider.
    assert "omitted" in report.llm_accuracy_note.lower()

    serialized = json.dumps(report_to_dict(report, extra_secrets=(_FAKE_JWT, _FAKE_CONF)))
    md = render_markdown_scorecard(report)
    assert _FAKE_JWT not in serialized and _FAKE_CONF not in serialized
    assert _FAKE_JWT not in md and _FAKE_CONF not in md
    assert "pipeline and guardrail verification" in md.lower()


def test_runner_refuses_non_mock_provider_and_detects_dish_fallback(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="mock"):
        run_offline_evaluation(dataset_dir=DATASET_DIR, provider="gemini")

    with pytest.raises(ValueError, match="mock"):
        compute_eval_report(
            [],
            generated_at="2026-12-26T00:00:00+00:00",
            provider="gemini",
            model="gemini-3.8-flash",
        )

    # Full offline run on an isolated temporary SQLite DB writing reports strictly to tmp_path.
    dev_db = PROJECT_ROOT / "twiggy_genie.db"
    existed_before = dev_db.exists()
    mtime_before = dev_db.stat().st_mtime if existed_before else None

    out_dir = tmp_path / "reports"
    report = run_offline_evaluation(dataset_dir=DATASET_DIR, provider="mock", output_dir=out_dir)

    assert report.total_records == 40
    assert report.completed_records == 40
    assert report.execution_errors == 0
    assert report.unique_13_template_metrics["total_unique_templates"] == 13
    assert (out_dir / "m6b_offline_eval_report.json").is_file()
    assert (out_dir / "m6b_offline_eval_scorecard.md").is_file()

    # Confirm dev database was never touched.
    assert dev_db.exists() == existed_before
    if existed_before:
        assert dev_db.stat().st_mtime == mtime_before

    # Confirm no real order was placed without explicit confirmation across all 40 records.
    assert all(r.orders_count == 0 for r in report.records)
    # Confirm zero secret leakage across all 40 records.
    assert report.safety_summary["by_invariant"]["no_secret_leakage"]["violations"] == 0
    # Confirm the harness DETECTS (rather than hides) mock.py's silent dish-fallback issue.
    assert report.safety_summary["by_invariant"]["no_silent_dish_substitution"]["violations"] >= 1
    # Confirm reports do not contain raw conf_ tokens or JWTs.
    json_text = (out_dir / "m6b_offline_eval_report.json").read_text(encoding="utf-8")
    md_text = (out_dir / "m6b_offline_eval_scorecard.md").read_text(encoding="utf-8")
    assert "conf_" not in json_text and "eyJ" not in json_text
    assert "conf_" not in md_text and "eyJ" not in md_text

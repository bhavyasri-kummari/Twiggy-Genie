"""Offline evaluation harness for Twiggy Genie (Milestone 6 — Stage M6-B).

Strictly read-only with respect to `twiggy_genie_v1/`. Uses isolated temporary
SQLite databases and `MockLLMProvider` for deterministic pipeline and guardrail
verification (NOT genuine LLM accuracy measurement).
"""

from eval.labels import (
    EXPECTED_INTENT_COUNT,
    EXPECTED_UNIQUE_TEMPLATE_COUNT,
    INTENT_EVAL_LABELS,
    BenchmarkIntent,
    IntentLabelSpec,
    count_unique_templates,
    load_benchmark_intents,
)
from eval.metrics import (
    AssertionResult,
    EvalReport,
    RecordEvalResult,
    SafetyCheckResult,
    compute_eval_report,
    render_markdown_scorecard,
    report_to_dict,
)
from eval.runner import run_offline_evaluation

__all__ = [
    "AssertionResult",
    "BenchmarkIntent",
    "EXPECTED_INTENT_COUNT",
    "EXPECTED_UNIQUE_TEMPLATE_COUNT",
    "EvalReport",
    "INTENT_EVAL_LABELS",
    "IntentLabelSpec",
    "RecordEvalResult",
    "SafetyCheckResult",
    "compute_eval_report",
    "count_unique_templates",
    "load_benchmark_intents",
    "render_markdown_scorecard",
    "report_to_dict",
    "run_offline_evaluation",
]

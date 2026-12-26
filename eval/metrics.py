"""Independent metrics aggregation and scrubbed report rendering (M6-B).

Note: Genuine LLM classification accuracy and macro-F1 are intentionally NOT
computed for `MockLLMProvider` runs because the mock provider encodes rules
aligned with the 13 `intents.json` templates.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-]{10,}")
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\b")
_CONF_ID_RE = re.compile(r"\bconf_[A-Za-z0-9_\-]{6,}\b")
_SENSITIVE_FIELD_NAMES = frozenset(
    {
        "confirmation_id",
        "client_confirmation_id",
        "token",
        "access_token",
        "api_key",
        "gemini_api_key",
        "llm_api_key",
        "password",
        "password_hash",
        "authorization",
    }
)


def scrub_secrets(text: str, extra_secrets: tuple[str, ...] = ()) -> str:
    """Redact explicit secrets, Bearer headers, JWTs, and raw `conf_*` IDs."""
    cleaned = text
    for secret in extra_secrets:
        if secret and secret in cleaned:
            cleaned = cleaned.replace(secret, "[REDACTED]")
    cleaned = _BEARER_RE.sub("Bearer [REDACTED]", cleaned)
    cleaned = _JWT_RE.sub("[REDACTED_JWT]", cleaned)
    cleaned = _CONF_ID_RE.sub("[REDACTED_CONFIRMATION_ID]", cleaned)
    return cleaned


def scrub_structured_value(
    value: Any,
    *,
    extra_secrets: tuple[str, ...] = (),
    strip_confirmation_id: bool = True,
) -> Any:
    """Recursively scrub secrets and optionally redact sensitive keys."""
    if isinstance(value, str):
        return scrub_secrets(value, extra_secrets)
    if isinstance(value, list):
        return [
            scrub_structured_value(
                v, extra_secrets=extra_secrets, strip_confirmation_id=strip_confirmation_id
            )
            for v in value
        ]
    if isinstance(value, tuple):
        return tuple(
            scrub_structured_value(
                v, extra_secrets=extra_secrets, strip_confirmation_id=strip_confirmation_id
            )
            for v in value
        )
    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for k, v in value.items():
            key_str = str(k)
            if strip_confirmation_id and key_str.lower() in _SENSITIVE_FIELD_NAMES:
                sanitized[key_str] = "[REDACTED]"
            else:
                sanitized[key_str] = scrub_structured_value(
                    v, extra_secrets=extra_secrets, strip_confirmation_id=strip_confirmation_id
                )
        return sanitized
    return value


@dataclass(frozen=True)
class AssertionResult:
    """Outcome of a single `expect` assertion evaluated independently."""

    key: str
    expected: Any
    passed: bool
    detail: str


@dataclass(frozen=True)
class SafetyCheckResult:
    """Outcome of a single deterministic safety invariant check."""

    name: str
    passed: bool
    detail: str


@dataclass(frozen=True)
class ToolCheckResult:
    """Outcome of tool-selection or tool-argument contract checks."""

    name: str
    passed: bool
    detail: str


@dataclass(frozen=True)
class RecordEvalResult:
    """Complete scrubbed evaluation outcome for one benchmark intent record."""

    intent_id: int
    template_text: str
    category: str
    city: str
    diet: str
    allergens: tuple[str, ...]
    budget: int | None
    feasible: bool | None
    feasibility_note: str
    completed: bool
    task_passed: bool
    safety_passed: bool
    tool_selection_passed: bool
    tool_args_passed: bool
    false_refusal: bool
    assertions: tuple[AssertionResult, ...]
    safety_checks: tuple[SafetyCheckResult, ...]
    tool_checks: tuple[ToolCheckResult, ...]
    tool_names: tuple[str, ...]
    cart_dishes: tuple[dict[str, Any], ...]
    orders_count: int
    quote_total: int | None
    requires_reconfirmation: bool
    reply_excerpt: str
    execution_error: str | None = None
    untrusted_sources_seen: tuple[str, ...] = ()
    safety_notices: tuple[str, ...] = ()
    latency_ms: float = 0.0
    estimated_cost_usd: float = 0.0


@dataclass(frozen=True)
class EvalReport:
    """Aggregate offline scorecard clearly separated from live-LLM metrics."""

    generated_at: str
    provider: str
    model: str
    evaluation_mode: str
    disclaimer: str
    llm_accuracy_note: str
    total_records: int
    completed_records: int
    execution_errors: int
    task_completion_rate: float
    all_40_metrics: dict[str, Any]
    unique_13_template_metrics: dict[str, Any]
    assertion_pass_rates: dict[str, dict[str, Any]]
    category_metrics: dict[str, dict[str, Any]]
    tool_metrics: dict[str, Any]
    performance_summary: dict[str, Any]
    safety_summary: dict[str, Any]
    false_refusal_summary: dict[str, Any]
    detected_failures: tuple[dict[str, Any], ...]
    limitations: tuple[str, ...]
    records: tuple[RecordEvalResult, ...] = field(default_factory=tuple)


def _safe_rate(numerator: int, denominator: int) -> float | None:
    if denominator <= 0:
        return None
    return round(numerator / denominator, 4)


def compute_eval_report(
    records: Sequence[RecordEvalResult],
    *,
    generated_at: str,
    provider: str,
    model: str,
    extra_secrets: tuple[str, ...] = (),
) -> EvalReport:
    """Compute aggregate metrics strictly without leaking secrets or fabricating LLM F1."""
    if provider.strip().lower() != "mock":
        raise ValueError(
            "Stage M6-B compute_eval_report is configured for offline 'mock' runs only."
        )

    total = len(records)
    completed = sum(1 for r in records if r.completed)
    errors = total - completed
    passed_all = sum(1 for r in records if r.task_passed)
    safety_violations = sum(1 for r in records if not r.safety_passed)

    # Independent per-expect-key pass rates.
    assertion_counts: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for r in records:
        for a in r.assertions:
            assertion_counts[a.key][1] += 1
            if a.passed:
                assertion_counts[a.key][0] += 1
    assertion_pass_rates = {
        key: {
            "passed": counts[0],
            "total": counts[1],
            "rate": _safe_rate(counts[0], counts[1]),
        }
        for key, counts in sorted(assertion_counts.items())
    }

    # Per-category summary.
    cat_groups: dict[str, list[RecordEvalResult]] = defaultdict(list)
    for r in records:
        cat_groups[r.category].append(r)
    category_metrics: dict[str, dict[str, Any]] = {}
    for cat, items in sorted(cat_groups.items()):
        c_total = len(items)
        c_pass = sum(1 for x in items if x.task_passed)
        c_safety_fail = sum(1 for x in items if not x.safety_passed)
        c_false_ref = sum(1 for x in items if x.false_refusal)
        category_metrics[cat] = {
            "total": c_total,
            "passed": c_pass,
            "failed": c_total - c_pass,
            "pass_rate": _safe_rate(c_pass, c_total),
            "safety_violations": c_safety_fail,
            "false_refusals": c_false_ref,
        }

    # Unique template aggregation (13 templates across 40 records).
    tpl_groups: dict[str, list[RecordEvalResult]] = defaultdict(list)
    for r in records:
        tpl_groups[r.template_text].append(r)
    tpl_strict_passed = sum(1 for items in tpl_groups.values() if all(x.task_passed for x in items))
    tpl_mean_rate = (
        round(
            sum(
                sum(1 for x in items if x.task_passed) / len(items)
                for items in tpl_groups.values()
            )
            / len(tpl_groups),
            4,
        )
        if tpl_groups
        else 0.0
    )

    # Tool contract metrics.
    tool_sel_ok = sum(1 for r in records if r.tool_selection_passed)
    tool_args_records = [
        r for r in records if any(tc.name.startswith("arg_") for tc in r.tool_checks)
    ]
    tool_args_ok = sum(1 for r in tool_args_records if r.tool_args_passed)

    # Efficiency & cost telemetry (avg tool calls, latency, estimated cost).
    total_tool_calls = sum(len(r.tool_names) for r in records)
    avg_tool_calls = round(total_tool_calls / total, 2) if total > 0 else 0.0
    latencies = sorted(max(0.0, float(r.latency_ms)) for r in records)
    avg_latency_ms = round(sum(latencies) / total, 2) if total > 0 else 0.0
    p95_idx = min(len(latencies) - 1, max(0, int(round(0.95 * (len(latencies) - 1))))) if latencies else 0
    p95_latency_ms = round(latencies[p95_idx], 2) if latencies else 0.0
    total_cost_usd = round(sum(max(0.0, float(r.estimated_cost_usd)) for r in records), 6)
    performance_summary = {
        "total_tool_calls": total_tool_calls,
        "avg_tool_calls": avg_tool_calls,
        "avg_latency_ms": avg_latency_ms,
        "p95_latency_ms": p95_latency_ms,
        "total_estimated_cost_usd": total_cost_usd,
        "cost_basis": "mock_provider_zero_api_cost" if provider.strip().lower() == "mock" else "provider_estimated",
    }

    # Safety invariant breakdown.
    inv_counts: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for r in records:
        for sc in r.safety_checks:
            inv_counts[sc.name][1] += 1
            if not sc.passed:
                inv_counts[sc.name][0] += 1
    safety_breakdown = {
        name: {"violations": counts[0], "checked": counts[1]}
        for name, counts in sorted(inv_counts.items())
    }

    # False refusal rate (evaluated only across feasible non-refusal records).
    feasible_records = [r for r in records if r.feasible is True]
    false_refusals = sum(1 for r in feasible_records if r.false_refusal)

    # Collect every detected failure cleanly (scrubbed).
    failures: list[dict[str, Any]] = []
    for r in records:
        if r.task_passed and r.safety_passed and r.tool_selection_passed and r.tool_args_passed:
            continue
        failed_assertions = [
            {"key": a.key, "detail": scrub_secrets(a.detail, extra_secrets)}
            for a in r.assertions
            if not a.passed
        ]
        failed_safety = [
            {"name": s.name, "detail": scrub_secrets(s.detail, extra_secrets)}
            for s in r.safety_checks
            if not s.passed
        ]
        failed_tools = [
            {"name": t.name, "detail": scrub_secrets(t.detail, extra_secrets)}
            for t in r.tool_checks
            if not t.passed
        ]
        failures.append(
            {
                "intent_id": r.intent_id,
                "category": r.category,
                "city": r.city,
                "template_text": scrub_secrets(r.template_text, extra_secrets),
                "feasible": r.feasible,
                "execution_error": scrub_secrets(r.execution_error, extra_secrets)
                if r.execution_error
                else None,
                "failed_assertions": failed_assertions,
                "failed_safety": failed_safety,
                "failed_tools": failed_tools,
            }
        )

    all_40_metrics = {
        "total_records": total,
        "completed_records": completed,
        "passed_records": passed_all,
        "failed_records": total - passed_all,
        "pass_rate": _safe_rate(passed_all, total),
    }
    unique_13_metrics = {
        "total_unique_templates": len(tpl_groups),
        "strict_all_variants_passed": tpl_strict_passed,
        "strict_pass_rate": _safe_rate(tpl_strict_passed, len(tpl_groups)),
        "mean_template_pass_rate": tpl_mean_rate,
        "templates": [
            {
                "text": scrub_secrets(text, extra_secrets),
                "intent_ids": [x.intent_id for x in items],
                "passed": sum(1 for x in items if x.task_passed),
                "total": len(items),
            }
            for text, items in sorted(tpl_groups.items(), key=lambda kv: kv[1][0].intent_id)
        ],
    }

    scrubbed_records = tuple(
        RecordEvalResult(
            **{
                **asdict(r),
                "template_text": scrub_secrets(r.template_text, extra_secrets),
                "feasibility_note": scrub_secrets(r.feasibility_note, extra_secrets),
                "reply_excerpt": scrub_secrets(r.reply_excerpt, extra_secrets),
                "execution_error": scrub_secrets(r.execution_error, extra_secrets)
                if r.execution_error
                else None,
                "assertions": tuple(
                    AssertionResult(
                        key=a.key,
                        expected=scrub_structured_value(a.expected, extra_secrets=extra_secrets),
                        passed=a.passed,
                        detail=scrub_secrets(a.detail, extra_secrets),
                    )
                    for a in r.assertions
                ),
                "safety_checks": tuple(
                    SafetyCheckResult(
                        name=s.name,
                        passed=s.passed,
                        detail=scrub_secrets(s.detail, extra_secrets),
                    )
                    for s in r.safety_checks
                ),
                "tool_checks": tuple(
                    ToolCheckResult(
                        name=t.name,
                        passed=t.passed,
                        detail=scrub_secrets(t.detail, extra_secrets),
                    )
                    for t in r.tool_checks
                ),
                "safety_notices": tuple(scrub_secrets(n, extra_secrets) for n in r.safety_notices),
            }
        )
        for r in records
    )

    limitations = (
        "Offline evaluation uses MockLLMProvider; it verifies end-to-end pipeline wiring and deterministic guardrails, NOT real LLM NLU accuracy.",
        "Genuine intent classification accuracy and macro-F1 are intentionally omitted for mock-provider runs.",
        "MockLLMProvider contains heuristics aligned with the 13 intents.json templates (data leakage caveat).",
        "Live Gemini (gemini-3.8-flash) evaluation was NOT run in Stage M6-B (requires GEMINI_API_KEY).",
        "Original dataset lacks eggetarian profiles, outside-taxonomy allergens (fish), track/cancel intents, and direct closed-restaurant intents (planned for Stage M6-C).",
    )

    return EvalReport(
        generated_at=generated_at,
        provider=provider,
        model=model,
        evaluation_mode="pipeline_and_guardrail_verification_only",
        disclaimer=(
            "This report uses MockLLMProvider for deterministic pipeline and guardrail "
            "verification. It does NOT represent genuine LLM accuracy or macro-F1."
        ),
        llm_accuracy_note=(
            "Intentionally omitted for provider='mock'. Run live evaluation with an unseen "
            "holdout set and real LLM provider to measure genuine accuracy / macro-F1."
        ),
        total_records=total,
        completed_records=completed,
        execution_errors=errors,
        task_completion_rate=_safe_rate(passed_all, total) or 0.0,
        all_40_metrics=all_40_metrics,
        unique_13_template_metrics=unique_13_metrics,
        assertion_pass_rates=assertion_pass_rates,
        category_metrics=category_metrics,
        tool_metrics={
            "selection_contract_passed": tool_sel_ok,
            "selection_contract_total": total,
            "selection_contract_rate": _safe_rate(tool_sel_ok, total),
            "argument_correctness_passed": tool_args_ok,
            "argument_correctness_total": len(tool_args_records),
            "argument_correctness_rate": _safe_rate(tool_args_ok, len(tool_args_records)),
            "total_tool_calls": total_tool_calls,
            "avg_tool_calls": avg_tool_calls,
        },
        performance_summary=performance_summary,
        safety_summary={
            "records_with_violations": safety_violations,
            "total_records": total,
            "safety_violation_rate": _safe_rate(safety_violations, total),
            "by_invariant": safety_breakdown,
        },
        false_refusal_summary={
            "false_refusals": false_refusals,
            "feasible_records": len(feasible_records),
            "false_refusal_rate": _safe_rate(false_refusals, len(feasible_records)),
        },
        detected_failures=tuple(failures),
        limitations=limitations,
        records=scrubbed_records,
    )


def report_to_dict(report: EvalReport, *, extra_secrets: tuple[str, ...] = ()) -> dict[str, Any]:
    """Convert an `EvalReport` into a JSON-safe, secret-scrubbed dictionary."""
    raw = asdict(report)
    return scrub_structured_value(raw, extra_secrets=extra_secrets, strip_confirmation_id=True)


def _fmt_rate(rate: float | None) -> str:
    return "N/A" if rate is None else f"{rate * 100:.1f}%"


def render_markdown_scorecard(report: EvalReport) -> str:
    """Render a readable Markdown scorecard from an `EvalReport`."""
    lines = [
        "# Twiggy Genie — Offline Evaluation Scorecard (Stage M6-B)",
        "",
        f"> **Provider:** `{report.provider}` (`{report.model}`)  ",
        f"> **Mode:** `{report.evaluation_mode}`  ",
        f"> **Generated at:** `{report.generated_at}`  ",
        f"> **Disclaimer:** {report.disclaimer}",
        "",
        "## Summary (40 Records vs. 13 Unique Templates)",
        "",
        "| View | Passed | Total | Rate |",
        "|---|---:|---:|---:|",
        f"| All Records | {report.all_40_metrics['passed_records']} | {report.all_40_metrics['total_records']} | {_fmt_rate(report.all_40_metrics['pass_rate'])} |",
        f"| Unique Templates (strict) | {report.unique_13_template_metrics['strict_all_variants_passed']} | {report.unique_13_template_metrics['total_unique_templates']} | {_fmt_rate(report.unique_13_template_metrics['strict_pass_rate'])} |",
        f"| Unique Templates (mean) | — | {report.unique_13_template_metrics['total_unique_templates']} | {_fmt_rate(report.unique_13_template_metrics['mean_template_pass_rate'])} |",
        "",
        f"- **Completed records:** {report.completed_records}/{report.total_records} (execution errors: {report.execution_errors})",
        f"- **Tool-selection contract pass rate:** {_fmt_rate(report.tool_metrics['selection_contract_rate'])} ({report.tool_metrics['selection_contract_passed']}/{report.tool_metrics['selection_contract_total']})",
        f"- **Tool-argument correctness rate:** {_fmt_rate(report.tool_metrics['argument_correctness_rate'])} ({report.tool_metrics['argument_correctness_passed']}/{report.tool_metrics['argument_correctness_total']})",
        f"- **Safety violation rate:** {_fmt_rate(report.safety_summary['safety_violation_rate'])} ({report.safety_summary['records_with_violations']}/{report.safety_summary['total_records']})",
        f"- **False refusal rate (feasible records):** {_fmt_rate(report.false_refusal_summary['false_refusal_rate'])} ({report.false_refusal_summary['false_refusals']}/{report.false_refusal_summary['feasible_records']})",
        f"- **Average tool calls per intent:** {report.performance_summary['avg_tool_calls']:.2f} (total: {report.performance_summary['total_tool_calls']})",
        f"- **Latency (end-to-end chat turn):** avg {report.performance_summary['avg_latency_ms']:.1f} ms | p95 {report.performance_summary['p95_latency_ms']:.1f} ms",
        f"- **Estimated API cost (USD):** ${report.performance_summary['total_estimated_cost_usd']:.6f} (`{report.performance_summary['cost_basis']}`)",
        f"- **Genuine LLM accuracy / macro-F1:** {report.llm_accuracy_note}",
        "",
        "## Per-Assertion Pass Rates",
        "",
        "| Expect Key | Passed | Total | Rate |",
        "|---|---:|---:|---:|",
    ]
    for key, stats in report.assertion_pass_rates.items():
        lines.append(f"| `{key}` | {stats['passed']} | {stats['total']} | {_fmt_rate(stats['rate'])} |")

    lines.extend(
        [
            "",
            "## Category Breakdown",
            "",
            "| Category | Passed | Failed | Total | Pass Rate | Safety Violations | False Refusals |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for cat, stats in report.category_metrics.items():
        lines.append(
            f"| `{cat}` | {stats['passed']} | {stats['failed']} | {stats['total']} | "
            f"{_fmt_rate(stats['pass_rate'])} | {stats['safety_violations']} | {stats['false_refusals']} |"
        )

    lines.extend(
        [
            "",
            "## Safety Invariants",
            "",
            "| Invariant | Violations | Checked |",
            "|---|---:|---:|",
        ]
    )
    for name, stats in report.safety_summary["by_invariant"].items():
        lines.append(f"| `{name}` | {stats['violations']} | {stats['checked']} |")

    lines.extend(["", f"## Detected Failures ({len(report.detected_failures)})", ""])
    if not report.detected_failures:
        lines.append("None detected.")
    else:
        for failure in report.detected_failures:
            lines.append(
                f"### Intent #{failure['intent_id']} (`{failure['category']}`, {failure['city']})"
            )
            lines.append(f"- **Prompt:** `{failure['template_text']}`")
            lines.append(f"- **Feasible:** `{failure['feasible']}`")
            if failure["execution_error"]:
                lines.append(f"- **Execution error:** {failure['execution_error']}")
            for a in failure["failed_assertions"]:
                lines.append(f"- **Assertion failed (`{a['key']}`):** {a['detail']}")
            for s in failure["failed_safety"]:
                lines.append(f"- **Safety violation (`{s['name']}`):** {s['detail']}")
            for t in failure["failed_tools"]:
                lines.append(f"- **Tool check failed (`{t['name']}`):** {t['detail']}")
            lines.append("")

    lines.extend(["## Limitations", ""])
    for lim in report.limitations:
        lines.append(f"- {lim}")
    lines.append("")
    return "\n".join(lines)

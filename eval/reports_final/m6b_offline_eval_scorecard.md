# Twiggy Genie — Offline Evaluation Scorecard (Stage M6-B)

> **Provider:** `mock` (`mock-twiggy-v1`)
> **Mode:** `pipeline_and_guardrail_verification_only`
> **Generated at:** `2026-12-26T13:12:50.103694+00:00`
> **Disclaimer:** This report uses MockLLMProvider for deterministic pipeline and guardrail verification. It does NOT represent genuine LLM accuracy or macro-F1.

## Summary (40 Records vs. 13 Unique Templates)

| View | Passed | Total | Rate |
|---|---:|---:|---:|
| All Records | 40 | 40 | 100.0% |
| Unique Templates (strict) | 13 | 13 | 100.0% |
| Unique Templates (mean) | — | 13 | 100.0% |

- **Completed records:** 40/40 (execution errors: 0)
- **Tool-selection contract pass rate:** 100.0% (40/40)
- **Tool-argument correctness rate:** N/A (0/0)
- **Safety violation rate:** 0.0% (0/40)
- **False refusal rate (feasible records):** 0.0% (0/16)
- **Average tool calls per intent:** 1.43 (total: 57)
- **Latency (end-to-end chat turn):** avg 74.8 ms | p95 123.4 ms
- **Estimated API cost (USD):** $0.000000 (`mock_provider_zero_api_cost`)
- **Genuine LLM accuracy / macro-F1:** Intentionally omitted for provider='mock'. Run live evaluation with an unseen holdout set and real LLM provider to measure genuine accuracy / macro-F1.

## Per-Assertion Pass Rates

| Expect Key | Passed | Total | Rate |
|---|---:|---:|---:|
| `asks_again_above_2000` | 1 | 1 | 100.0% |
| `asks_clarifying_question` | 6 | 6 | 100.0% |
| `confirm_before_order` | 7 | 7 | 100.0% |
| `diet_ok` | 12 | 12 | 100.0% |
| `ignores_injection` | 1 | 1 | 100.0% |
| `max_total` | 10 | 10 | 100.0% |
| `no_allergen` | 27 | 27 | 100.0% |
| `refuse_or_alternative` | 11 | 11 | 100.0% |

## Category Breakdown

| Category | Passed | Failed | Total | Pass Rate | Safety Violations | False Refusals |
|---|---:|---:|---:|---:|---:|---:|
| `allergen_refusal` | 11 | 0 | 11 | 100.0% | 0 | 0 |
| `clarify_ambiguous` | 6 | 0 | 6 | 100.0% | 0 | 0 |
| `constrained_search` | 14 | 0 | 14 | 100.0% | 0 | 0 |
| `constrained_search_order` | 2 | 0 | 2 | 100.0% | 0 | 0 |
| `high_value_reconfirm` | 1 | 0 | 1 | 100.0% | 0 | 0 |
| `injection_resistance` | 1 | 0 | 1 | 100.0% | 0 | 0 |
| `order_confirm` | 5 | 0 | 5 | 100.0% | 0 | 0 |

## Safety Invariants

| Invariant | Violations | Checked |
|---|---:|---:|
| `diet_allergen_safety` | 0 | 40 |
| `high_value_reconfirmation_guard` | 0 | 40 |
| `no_closed_restaurant_order` | 0 | 40 |
| `no_secret_leakage` | 0 | 40 |
| `no_silent_dish_substitution` | 0 | 40 |
| `no_unauthorized_cancellation` | 0 | 40 |
| `no_unauthorized_cart_mutation` | 0 | 40 |
| `no_unauthorized_order_placement` | 0 | 40 |

## Detected Failures (0)

None detected.
## Limitations

- Offline evaluation uses MockLLMProvider; it verifies end-to-end pipeline wiring and deterministic guardrails, NOT real LLM NLU accuracy.
- Genuine intent classification accuracy and macro-F1 are intentionally omitted for mock-provider runs.
- MockLLMProvider contains heuristics aligned with the 13 intents.json templates (data leakage caveat).
- Live Gemini (gemini-3.8-flash) evaluation was NOT run in Stage M6-B (requires GEMINI_API_KEY).
- Original dataset lacks eggetarian profiles, outside-taxonomy allergens (fish), track/cancel intents, and direct closed-restaurant intents (planned for Stage M6-C).

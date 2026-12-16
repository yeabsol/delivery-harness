# TicketFacts parser re-review

Review the commit after `fb1f45d` on `interim/halden-direct`. The coordinator authorized a parser-only correction. The three free-text fields `item`, `kit_part` and `order_number` now normalize explicit JSON `null` to `""`. Their type and length checks still run. The existing enums, booleans, nullable `missing_parts`, and rejection of extra fields keep their previous behavior. The prompt and policy were kept at the prior candidate.

All 75 interim tests passed. Claude’s `live2.py` loop was replayed with fictional customer messages drawn from official cases E1–E10, using the current prompt and the dedicated Gemini free project. All ten responses parsed on Flash-Lite 3.1 in ten provider requests. The slowest provider response was 5.85 seconds. The probe measures interpretation and parser compatibility. The script’s printed action column is a preference heuristic, so the separate offline policy replay is the evidence for policy outcomes. See `evidence/interim-parser/`.

The live model sometimes supplied semantically incorrect values that still passed strict typing. It returned `kit_part="unknown"` for E1–E4 and put `cook kit` in `kit_part` for E9. The existing policy then handed those cases to a person. E7 also went to a person because the model reported an unknown condition. These are separate from null handling and remain relevant to Halden readiness.

The API accepted ten requests without rate-limit errors and returned no numeric quota headers. The previously recorded project limits were 500 daily and 15 per minute per Flash-Lite model. Remaining project-wide usage could not be verified because the quota dashboard required sign-in. [Google AI Studio rate limits](https://aistudio.google.com/docs/rate-limits)

## Interview preparation

Explain why an explicit null and an omitted optional text field have the same meaning for the parser, while numbers in text fields, invalid intent and risk values, and extra fields still raise validation errors. The ten-case probe exercises the real response format and leaves the interim’s policy safety controls in place.

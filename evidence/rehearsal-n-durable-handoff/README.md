# Rehearsal N durable corrections handoff

**Frozen candidate** `7536599060d50581f83b238db1b276f9864d6d07` on `codex/rehearsal-n-durable-corrections`. Parent `c46a3c2a3b7123b57f539e52750c2ef2c67b4c1f` remains frozen on its original branch. Findings and archived inputs are at `306a1f71ffcaba2667793fad92b0c93337b479b9:evidence/rehearsal-n/`.

| Finding | Correction |
|---|---|
| N1 · Requirement lost | Explicit transitions to service-declared states are carried verbatim from the request, documents, or conversation into sourced mold rules when the draft omits them. Examiner prompts show the sources, and coverage for an explicit positive transition requires an actual state assertion. Builder and examiner instructions distinguish conflicting outcomes from independent completion steps. `src/harness/mold.py:167`, `src/harness/checks.py:722`. |
| N1 · Unsupported check | A nonfinancial `never` or `never_at` needs a prohibition in the cited rules that applies at the delivery. Unsupported expectations are refused before the gate. The gate remains strict. `src/harness/checks.py:540`. |
| N2 · Nonpositive payments | The examiner refuses expected payment calls with nonpositive amounts. The gateway requires a finite positive amount for identified payment fields before approval and dispatch, while stored completed results retain their retry behavior. `src/harness/gateway.py:309`. |
| N4 · Discovery retries | Otherwise-usable interview plans retain their actions and evidence. Missing, bogus, or unanswered citations stay visibly unsettled. Malformed plans still need correction. `src/harness/discovery.py:587`. |

**PASS — focused offline verification.** 46 passed, 324 deselected in 82.62 seconds, including scripted release, shift and version switch. A read-only check against commit `306a1f7` recovered the archived completion instruction with a source and rejected the archived unsupported status prohibition. No archived delivery was run. Tests used the preserved Linux review image with networking disabled and candidate inputs mounted read-only.

```text
python -m pytest -q -p no:cacheprovider tests/test_rehearsal_n_durable.py tests/test_rehearsal_m.py tests/test_pipeline.py tests/test_review_2598bf8.py tests/test_review_5f1d853.py tests/test_shared_improvements.py tests/test_guardrails.py -k 'rehearsal_n_durable or rehearsal_m or never_settled or error_settles or unanswered_question_settles or goes_from_discovery or goes_live_beside or wrong_calls or kill_switch or approval_limit'
```

**Remaining limitations.** Automatic source recovery covers recognizable state instructions with schema-declared values. Other prose obligations and arbitrary business conditions still depend on the mold and examiner, and vague discovery citations still need human review. The live reset response remains unresolved under Q22. The full regression suite and independent functional review are assigned to Claude. The real-model end-to-end flow on this candidate remains **NOT TESTED**.

**N3 transaction ownership remains a graded-release blocker.** The authorized specialist workflow must independently corroborate payment ownership from trusted event or service evidence and validate refusal on missing, ambiguous, or conflicting ownership across retries and versions. The finding and defensive requirements are recorded in `planning/OPEN_QUESTIONS.md:27`. Transaction-ownership code was left unchanged and specialist verification is outstanding. No rehearsal, deployment, model API call, or graded attempt was made.

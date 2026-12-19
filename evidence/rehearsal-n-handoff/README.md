# Functional review handoff for Claude Code

18 December 2026 · TRP2 Week 2 Verified Delivery Harness

| Ref | Exact commit |
|---|---|
| Candidate on `codex/rehearsal-n-readiness` | `a3e4265f671ecdf508d00c062f459d3b73c18f4b` |
| Frozen baseline on `graded-blockers` | `fe2acdbea3257621c6f6d2cdb7f6bb494997a694` |
| Coordinator handover on `coding-agent-handover` | `1ac72983ecdf53edbf408c7141953b631c22e7a3` |

**Rehearsal N — BLOCKED pending Claude Code's independent functional review and coordinator approval.** Implementation and offline verification of T1–T3 are complete. The candidate is ready for independent review. A real-model release, shift, and in-traffic switch remain **NOT TESTED** on this candidate.

## Changes to review

| Task | Behaviour and review points |
|---|---|
| T1 · Examiner fixtures | Automatic event fixtures and explicit fixtures now use the same discovery-sample lookup. The L-900 fixture retains its 4,000-cent deposit even when L-901's 18,000-cent sample is the service default. Distinct records in consecutive events each get a fixture, and explicit fixtures keep their specified values. Review `src/harness/checks.py` and `tests/test_rehearsal_m.py`. |
| T2 · Rehearsal verdict | The shift and change verdicts now include signed replies, required member answers, and all delivery response timings against Juniper's default 60-second Factory deadline. The simulator retries the identical delivery request and compares the complete first response, including the serving version. It retains the separate duplicate-event deliveries with fresh request IDs and still checks duplicate effects. Change coverage includes retries of deliveries from before, during, and after the switch. Staff-handled cases still follow their documented escalation policy. Review `scripts/rehearsal_world.py`, `tests/test_rehearsal_m.py`, and `tests/test_pipeline.py`. |
| T3 · Practice reset | Numeric result values and numeric strings now use the same rule when bare or nested in result carriers, status fields, and lists. Explicit success can still carry the legacy zero diagnostic code. Unrelated numeric counters retain their meaning. The live completion response remains an unresolved platform question recorded under Q22. Review `src/harness/discovery.py`, `planning/OPEN_QUESTIONS.md`, `tests/test_graded_blockers.py`, and `tests/test_guardrails.py`. |

Official contract requirements exercised locally are the default delivery deadline and the first-result rule for the same request ID. The coordinator approved T1–T3. The release gate, payment and approval controls, operator stop, and routing and quota settings retain their existing code.

## Verification

| Status | Result |
|---|---|
| **PASS** | Focused regression suite, 88 passed and 186 deselected in 142.19 seconds. It covered the examiner, reset and retry cases and the scripted first release, shift, and live change. |
| **PASS** | One full Linux/amd64 regression suite on the final candidate code, **1,062 passed** in **589.36 seconds**. |
| **PASS** | Archived Rehearsal M replay, 54/60, 60/60, and 60/60 for the three saved versions. Existing artifacts were mounted read-only. This is a replay of saved apps and checks. |
| **PASS** | The candidate worktree and test image had identical normalized hashes across 84 source, test, script, and dependency files. Manifest SHA-256 `3e9785e47b8adf04790fe10d49213268ce8f8dbbf2ebd46c75711ef91bae2361`. |

The Linux/amd64 test image is `trp2-harness:rehearsal-n-test` at `sha256:a4da3dac0b1fdf7b8ecfa5ac688ed6be93ee9fc9682c92a6712b4b378f86d0fd`. The stock offline build needed an uncached package layer. This image uses the verified `candidate16` dependency layers with the candidate's `src/`, `scripts/`, and `tests/` copied over them. All verification containers ran with networking disabled.

```powershell
docker run --rm --network none trp2-harness:rehearsal-n-test python -m pytest -q -p no:cacheprovider tests/test_rehearsal_m.py tests/test_graded_blockers.py tests/test_guardrails.py tests/test_review_76dc578.py tests/test_pipeline.py -k "rehearsal_m or reset or goes_from_discovery or goes_live_beside or answer_format_of_the_live_world"
docker run --rm --network none trp2-harness:rehearsal-n-test python -m pytest -q -p no:cacheprovider
```

## Remaining verification

- Discovery fixtures prefer exact service arguments. Unseen records still use the existing synthetic template, and discovery topic references still need verification against the cited answers.
- Confirm the platform's live `practice_reset` completion response before relying on it in the intended environment. Ambiguous payment attribution and older approvals without a recorded route can still require staff. The stop applies before model dispatch, and examiner reply correction remains limited to the existing rejection case.
- After independent review and coordinator approval, pin a runtime image from the reviewed commit and verify Rehearsal N end to end. Check fresh examiner output and gate coverage, a healthy 1.0.0 release, correct replies and approvals, all 11 shift states, and a 1.1.0 switch under traffic. Confirm L-113 retains the old terms and L-114 through L-118 follow the new terms. Check timing, the serving version, and that retries produce no further effects.
- Hosted checks and specialist security verification remain outstanding. The specialist review belongs to the authorized workflow.

No model quota was consumed. No credential, frozen ref, existing evidence, or running deployment was changed. Rehearsal N and the graded run were not started.

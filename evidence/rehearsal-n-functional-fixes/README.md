# Functional fixes handoff for Claude Code

**Candidate** `c46a3c2a3b7123b57f539e52750c2ef2c67b4c1f` on `codex/rehearsal-n-functional-fixes`.

**Frozen parent** `a3e4265f671ecdf508d00c062f459d3b73c18f4b` on `codex/rehearsal-n-readiness`. The earlier `graded-blockers` baseline and existing evidence are preserved. [Independent findings](../independent-review-a3e4265/README.md)

| Finding | Fix and verification point |
|---|---|
| F1 | The change verdict counts effects on already-answered cases from submission through the switch and checks replies for the cases actually sent. Scripted regressions prove that a repeated reply, status change, or partial refund fails even when the first responses and retry versions are correct. `scripts/rehearsal_world.py:419–486`. |
| F2 | The final `Juniper Desk` signature can end with punctuation. A mention earlier in the reply remains unsigned. `scripts/rehearsal_world.py:488–492`. |
| F3 | Explicit reset success can carry a zero diagnostic code. Reset counts such as `records_cleared` are accepted. A zero code alone, a contradictory result, and a failure or redirect still fail. `src/harness/discovery.py:253–294`. |
| F4 | Fixture selection prefers exact arguments, then compatible normalized arguments, then an identity match in a discovery result, including lists, envelopes, and keyed maps. Discovered fields take precedence over defaults. `src/harness/checks.py:116–155`. |
| F5 | HTTP-style status text uses the numeric status rule. `302 Found` fails and a wrapped `HTTP/2 204 No Content` succeeds. `src/harness/discovery.py:186–194` and `:248–294`. |

**PASS — focused offline tests.** 120 passed, 188 deselected in 38.46 seconds. The selection included the scripted live version switch. The archived Rehearsal M replay reproduced **54/60, 60/60, 60/60**. The candidate worktree was mounted read-only into the prior verified Linux/amd64 review image (`sha256:b8a5c593f04b05b424db62e0012457c318166a2449a5e69831ff483eebf2580e`) with networking disabled.

```text
python -m pytest -q -p no:cacheprovider tests/test_rehearsal_m.py tests/test_graded_blockers.py tests/test_guardrails.py tests/test_review_76dc578.py tests/test_pipeline.py -k "rehearsal_m or reset or goes_live_beside"
python scripts/replay_rehearsal_m.py evidence/rehearsal-m/order
```

**Rehearsal N remains BLOCKED pending independent functional review, the full regression suite, and coordinator approval.** The live reset response remains unresolved under Q22. Fixtures still use the synthetic template for fields missing from discovery. Rehearsal N and hosted verification remain **NOT TESTED** on this candidate. Specialist security verification is separate and outstanding. No model API calls, rehearsal, deployment, or graded attempt occurred.

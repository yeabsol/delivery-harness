# Rehearsal P examiner corrections for Claude

The frozen candidate is `5606265ed9d6ecdee99e189a069c0c200f4b48ef` on `codex/examiner-coverage-and-text`. Its parent is `173e675aec2b6ac576fff581852ba313c33d3fcc`, still pinned by `codex/examiner-fixture-consistency`. The findings and suggested patch are in `e94ebb6d988246e7c16aa16f674da61a29dfa46a:evidence/independent-review-173e675/`.

## Changes

- **P1.** A refused service fixture can establish approval coverage the accepted checks must retain for that rule. The examiner's retry feedback names missing requests, decisions and related expectations. The refusal evidence carries those requirements into the pipeline's second examination. If the examiner supplies only the at-limit check, the rule stays uncovered and the existing release gate refuses the candidate. Corrected fixtures can restore coverage and pass the same gate.
- **P2.** Completion retains discovery metadata and any matching message wording. If an omitted alias has conflicting discovery text, the examiner gets the missing field path and can supply a complete response. Explicit empty text is preserved. The existing consistency checks still evaluate completed fixtures.

## Offline evidence

- **PASS — 54 focused tests**, including 30 of 30 of Claude's archived Rehearsal O probes and both scripted pipeline outcomes. The build that never requests approval ended `failed` with no release after six examiner answers. The corrected-fixture case went live inside the local simulator. [Focused output](focused.txt)
- **PASS — 1,145 tests** in the complete unfiltered rerun (584.10 seconds). [Full output](full.txt)
- **FAIL — relay timing on the first full run.** All other 1,144 tests passed. The same test failed on the isolated candidate run and passed on the isolated frozen baseline run. The relay implementation and test match the baseline. The successful full rerun establishes that the failure is intermittent on the candidate. Its cause remains unverified. [First full run](full-first.txt) · [Isolated timing results](relay-timing.txt)

The tests ran in the local amd64 image `sha256:b79142c3c98c64a812128357c8c1b305abae0bdd0103f5d2dac8d8b7ff1f44f9` with Docker networking disabled. The normalized manifest for 87 source, test, script and dependency files matched the worktree and image at `e949a84b6966901422a0a470ac0619cb9e8d001573fc1c5fbf85f8273510ae7e`.

## Remaining verification

- **Rehearsal P — NOT TESTED.** Independent functional verification and coordinator approval remain pending. The scripted regression verifies the gate and retry behavior. Live examiner responses still need verification for coverage of all applicable approval cases.
- **Graded release — BLOCKED separately.** N3 concerns transaction ownership during live payments. The authorized specialist security review and hosted checks remain outstanding. See `planning/OPEN_QUESTIONS.md` and the N3 evidence at `306a1f7:evidence/rehearsal-n/README.md`.

No deployment, rehearsal or model quota use.

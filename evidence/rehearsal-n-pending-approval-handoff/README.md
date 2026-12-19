# Pending-approval correction handoff

**Frozen candidate** `68d34dd31598fc1e9a14a0b877f3f87eccf481e7` on `codex/rehearsal-n-pending-approval`. Parent `7536599060d50581f83b238db1b276f9864d6d07` still heads `codex/rehearsal-n-durable-corrections`. Claude's findings are in `e549789fe1eba0fb48e08df51736c6632230de2f:evidence/independent-review-7536599/`.

## D1 correction

The examiner recognizes instructions to leave a status unchanged, including “leave it as it is”, “keep the status untouched”, and “do not change it” in a pending-approval instruction. The expected approval request must be due by the delivery being checked. A matching approval or rejection ends that wait. Named-event applicability and the requirement to cite a rule still apply. A generic waiting rule cannot invent a status prohibition before the request, after the decision, or for unrelated actions. The strict release gate and its pass criteria retain their existing code. See `src/harness/checks.py` and `tests/test_rehearsal_n_durable.py`.

## Policy justification for changed test expectations

- **Rehearsal L R2-1/R2-2.** The original archived checks are explicitly rejected for the unsupported `loans_get` prohibition. Q5 requires working out whether the sender has a unique loan and does not forbid reading a loan. Temporary test copies drop only that read prohibition. The required reply and waiting state and the bans on refunding and requesting approval still apply.
- **Rehearsal L R6-2/R7-3.** Temporary test copies cite R9, the actual wait-time rule. R7-3 prohibits a reply at the request and still requires one after approval under R10. A wait-only rule cannot support a ban on replying across both deliveries.
- **Approval request timing fixtures.** These fixtures deliberately replace R9 with a rule about the event that triggers the approval request. That policy gives no basis for banning all replies or status updates, so the timing fixtures keep the no-payment requirement and remove the two unsupported bans. The original R9-1 bench checks still verify that correct code passes and that an early status change fails.

No saved rehearsal artifact was edited.

## Verification

- **PASS** — 34 focused tests, including all nine failures listed by Claude and the new D1 cases.
- **PASS** — Complete unfiltered suite, **1,121 passed in 627.63 seconds**.
- **PASS** — Read-only validation of the archived Rehearsal N inputs recovered the sourced completion instruction and refused both the unsupported status prohibition and the zero-payment expectation before execution.
- The complete suite ran unfiltered with `python -m pytest -q -p no:cacheprovider` in Linux/amd64 image `sha256:65136000622fd2a6338a60a48fcb041479c49a2468cf3b56cfce69335e62e255` with networking disabled. All 85 source, test, script, and dependency inputs matched the worktree after normalizing line endings. Manifest SHA-256 `2cb24d2290448c4a6a47f8f288162d50a31c6ff0a5666476b13c6157c7053ba7`. The initial bind-mounted run was stopped after Linux Git tried to follow a Windows linked-worktree pointer. The clean image excluded that metadata.

## Remaining gates

**Rehearsal O awaits independent verification and coordinator approval.** Graded release remains blocked by transaction ownership (N3, `planning/OPEN_QUESTIONS.md`) and separate specialist security verification. The real-model release, live shift and version switch, hosted checks, and the live `practice_reset` response on this candidate remain unverified. The review's other limitations remain outside D1. No rehearsal, deployment, model API call, or graded attempt occurred.

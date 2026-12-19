# Attempt 2 integration handoff

Candidate `2ccc0edf2af16c574f444f43ad541ee2d5104a32` on `codex/attempt-2-integration`. The branch contains N3 `0f1238ab2e37ea0d7c4988b400a8e46469553ecb`, settlement `2ab979889b5aa4de019d21a8677da6634e8128a9` and Track A `9b0fdffda368a602f83e88a150a9695308b7fb52` as exact ancestors.

## Attempt 2 fixes

- **Staff reply.** A helpdesk or chat notice with no financial inputs keeps its messaging behavior when the description mentions a refund. Explicit payment fields and guards still apply. The regression checks that staff can receive a note after an ownership refusal.
- **G2.** In ticket worlds, only ticket creation can originate a payment or payment approval. An approval decision can continue only its recorded approved action, even below the normal threshold. Scheduled, settlement and unknown events cannot initiate payments. Archived legacy loan and message entry points remain available in legacy worlds. An older approval lacking recorded event provenance fails closed when handled as a continuation.
- **G1.** An independent nested order or subscription must carry its own ownership evidence. Components such as order lines can still use their enclosing verified record's owner.

## Verification and runtime

- **PASS — 14 focused tests** on the candidate. [Output](../evidence/integration-attempt2/focused-verified.txt)
- **PASS — all 1,221 tests in 733.45 seconds on the final rerun.** [Complete unfiltered output](../evidence/integration-attempt2/full-verified.txt)
- Offline test source manifest, 96 files, `dcdc3de1f738056e8d62aa37a949113e53beffc359bcde8c69d1b33f81175b9d`.
- Runtime `trp2-harness:larkspur-attempt2-2ccc0ed`, ID `sha256:92f76cf31b31e7861294fdb4eb139b2eefdf8f9c9b2bccb057dd6a2cdef7f5c2`, linux/amd64. Source and scripts match the frozen Git archive at `349e6fbb9ea48fd1d88dfa99bafe0756a524adaec9a13554e2aee34b98ab4fde`.

The first full run found two existing retry fixtures without an originating case. Those fixtures now provide a case at the same version as the gateway instance, and their retry assertions are preserved. [First full run](../evidence/integration-attempt2/full.txt)

## Remaining verification

Independent review, specialist verification, hosted Relay checks, live Larkspur behavior and the graded go decision remain pending. No successful Relay connection was observed by the time this image was verified. No running harness container was restarted or changed, and no deployment or graded attempt was started.

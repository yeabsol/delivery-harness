# N3 handoff to Claude Code

Frozen candidate `0f1238ab2e37ea0d7c4988b400a8e46469553ecb` on `codex/n3-verified-ownership`, directly based on `5606265ed9d6ecdee99e189a069c0c200f4b48ef`. Implementation worktree is `C:/Users/Dell/Desktop/trp-week2/n3-codex-work`. Track A and Claude Code's N3 worktree were left untouched.

## Review scope

- **Coordinator decision.** N3 requires world-backed sender ownership before an associated payment or approval request. The shared payment authorization path applies the same proof to both, including payment following an approval.
- **Implementation.** `identity.py` matches an anchored ticket sender with an owner from a read of the target record. Comparison uses an email or an account identifier in the same field namespace. It handles order and subscription identities, and lines contained in a verified order. Missing, conflicting or uncorroborated evidence fails closed with the existing `approval_unclear` response and a human-review reason. Model readings no longer establish case linkage.
- **Implementation.** `builder.py` instructs the generated app to route an ownership refusal to a person with a clear note. The authorization refusal is deterministic. Actual status and staff-note behavior depends on the generated handler and available services.
- **Regression fixture.** The existing opaque payment-target approval test now includes sender and owner records. Its expectation is unchanged. New coverage exercises misreads, quoted foreign IDs, absent owners, event-supplied foreign order IDs, missing targets, matching email/account, approval rejection and successful payment after approval.

## Verification

- **PASS — 130 focused tests**, including existing payment controls and new N3 cases. [Focused log](../evidence/n3-codex-final/focused-final.txt)
- **PASS — 1,161 tests in 604.98 seconds** [Complete unfiltered log](../evidence/n3-codex-final/full-verified.txt)
- Linux amd64 image `sha256:556f4257a78631a35c1bbe5c8c8c6179fc30a072dc65716d3cc46cb099a50274` with runtime networking disabled. Candidate manifest `2dbfcc0029fee1f31cd7b90f932c48cc9cd504335fc67300ead42cc0989e0b0b`.

## Remaining verification

- **NOT TESTED.** Live Larkspur sender and owner schemas, generated staff handoff and note, hosted approval and refund flow. Strict account/email verification is scoped to ticket-based cases and their approval continuations. Other event types retain their existing case-link checks with the model-reading fallback removed.
- **BLOCKED separately.** The settlement event identity finding in [Larkspur preflight](LARKSPUR_PREFLIGHT.md), independent specialist security verification and hosted checks remain outstanding. No Sim Hours action, deployment or push was performed.

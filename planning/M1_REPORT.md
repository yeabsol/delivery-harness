# M1 Foundation: approval report

For the coordinator and the owner. 15 December 2026.

**Code to approve:** `731f495` on branch `m1-foundation`. Later commits add documents, evidence and one check script; nothing under `src/` or `tests/` has changed since. Nothing is pushed.

**Status: corrections are needed, so this version should not be approved yet.** The official contract was published after `731f495` was reviewed. Five differences must be corrected first: [CONTRACT_V1_GAPS.md](CONTRACT_V1_GAPS.md). The signed call from another network is also open.

## Acceptance criteria

Evidence paths start from `evidence/`.

| Area | Status | Evidence |
|---|---|---|
| Signatures, timestamps, Origin | PASS | `m1-final/tests.txt` |
| Repeated `webhook-id` returns the first result | **FAIL** against the official contract: we answer 409 | `m1-final/contract_v1_check.txt` |
| Output fields follow the official contract | **FAIL**: `release` is an object, `summary` has no limit | `m1-final/contract_v1_check.txt` |
| Duplicate and simultaneous orders and requests | PASS, with a stand-in app | `m1-final/tests.txt` |
| Data kept after a killed process | PASS | `m1-final/ngrok_after_kill.json` |
| Four tools within 5, 10 and 5 s | PASS, under 2 s each through ngrok | `m1-final/ngrok_before_kill.json` |
| Serving version and run recorded on each delivery | PASS | `m1-final/tests.txt` |
| Safe calls to the world, separate tokens | PASS, with an imitated world | `m1-final/tests.txt` |
| Container on linux/amd64 | PASS | `m1/container.txt` |
| GitHub repository, issue, commit, push | PASS | `m1-final/github.json` |
| Two different live models | PASS; Gemini is slow | `m1-final/models_attempt_4.json`, `m1-final/models_groq_pair.json` |
| Aider unattended with a real model | PASS, one small file | `m1-final/aider_live_groq_qwen.json`, `m1-final/aider_live_gemini.json` |
| Fixed HTTPS address | PASS | `m1-final/ngrok_before_kill.json` |
| Health check from another network | PASS, owner's phone | `m1-final/external_owner_check.json` |
| **Signed MCP call from another network** | **NOT TESTED** | Ready: `scripts/verify_external_signed.py` |
| Credentials separate, and absent from Git, logs, image and exports | PASS | `m1-final/secret_scan.json`, `m1-final/compose_isolation.json` |
| Independent Codex review of `731f495` | PASS for local behaviour, as reported by Codex | [M1_FINAL.md](M1_FINAL.md) |

**Tests:** 122 passed, 0 failed. **Planted bugs:** 43 of 43 caught. Two review rounds found defects that our own tests had missed. All were reproduced, fixed and covered by tests: [M1_CORRECTIONS.md](M1_CORRECTIONS.md), [M1_FINAL.md](M1_FINAL.md).

## What approval does not cover

- The official contract check. It has not been run.
- Building, testing or deploying a product. That is M2.
- The sandbox.

## Carried into M2

1. **Model limits.** Gemini's stronger models allow 20 requests a day each, Groq 100 a day for GPT-OSS 120B. Stages must be spread over models, and requests counted before a run starts. Flash Lite and Gemma have far higher limits and suit simpler tasks, once tested. Figures: [PLAN.md](PLAN.md), "Models on free tiers".
2. **Gemini's speed.** 6 to 85 s for one word, with several timeouts. Fast answers inside a delivery should not depend on it.
3. **Reads must be known.** If the world does not mark read-only services, M2 must list them for each scenario.
4. **Aider's size.** It takes 663 MB and is not in the image yet.
5. **Uncertain operations** stop and wait for a person.
6. **Open questions** for the tutors: Q12 (Wednesday's deadline), Q21 (runs) and Q22 (reads): [OPEN_QUESTIONS.md](OPEN_QUESTIONS.md).

## Costs

None. Only free models were called. The Gemini project has no billing account, and the OpenRouter key's spending limit is 0.

## Interview preparation

In [M1_FINAL.md](M1_FINAL.md), last section: what was built, why it matters, how it works, which requirement it meets, one delivery followed from end to end, and likely questions.

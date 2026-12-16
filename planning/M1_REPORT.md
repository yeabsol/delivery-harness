# M1 Foundation: final report

For the coordinator and the owner. 16 December 2026.

**Approved code:** `bff5a05` on branch `m1-foundation`. It contains `01e2426` (contract corrections) and adds the Relay transport. Nothing is pushed.

**Status: not complete.** The contract differences are corrected ([CONTRACT_V1_GAPS.md](CONTRACT_V1_GAPS.md)) and Relay is added ([RELAY.md](RELAY.md)). The official **Check health over Relay passed** (832 ms). Codex approved `bff5a05` on 16 December, and the coordinator accepted that. Still open: the official checks on this version, and then the coordinator's approval to push and to start M2.

## Acceptance criteria

Evidence paths start from `evidence/`.

| Area | Status | Evidence |
|---|---|---|
| Signatures, timestamps, Origin | PASS | `m1-final/tests.txt` |
| Repeated `webhook-id` returns the first result, also when simultaneous, after a lost connection and after a restart | PASS | `m1-contract/tests.txt`, `m1-contract/public_after_kill.json` |
| Output fields follow the official contract | PASS | `m1-contract/tests.txt` |
| Duplicate and simultaneous orders and requests | PASS, with a stand-in app | `m1-final/tests.txt` |
| Data kept after a killed process | PASS | `m1-contract/public_after_kill.json` |
| Four tools within 5, 10 and 5 s | PASS, under 2 s each through ngrok | `m1-contract/public_before_kill.json` |
| Serving version and run recorded on each delivery | PASS | `m1-final/tests.txt` |
| Safe calls to the world, separate tokens | PASS, with an imitated world | `m1-final/tests.txt` |
| Container on linux/amd64 | PASS | `m1/container.txt` |
| GitHub repository, issue, commit, push | PASS | `m1-final/github.json` |
| Two different live models | PASS; Gemini is slow | `m1-final/models_attempt_4.json`, `m1-final/models_groq_pair.json` |
| Aider unattended with a real model | PASS, one small file | `m1-final/aider_live_groq_qwen.json`, `m1-final/aider_live_gemini.json` |
| Fixed HTTPS address | PASS | `m1-final/ngrok_before_kill.json` |
| Health check from another network | PASS, owner's phone | `m1-final/external_owner_check.json` |
| **Official Check health** (replaces the manual test from another network) | HTTPS: **FAIL**, `endpoint_unreachable`. **Relay: PASS**, 832 ms | [HEALTH_CHECK_DIAGNOSIS.md](HEALTH_CHECK_DIAGNOSIS.md), [RELAY.md](RELAY.md) |
| Relay: repeats, crashes, lost replies, deadlines, key storage | PASS, with an imitated relay | `m1-relay-expired/tests.txt` |
| Official Check health on `bff5a05` | **NOT TESTED** | `m1-official/` |
| Official Check contract | **NOT TESTED**. `deliver` will answer `rejected`, because nothing is live before M2. | [RELAY.md](RELAY.md) |
| Relay: Factory calls from the real platform | **NOT TESTED**. The fields are official, but no real call has come yet; Check contract will send the first. | [RELAY.md](RELAY.md) |
| Credentials separate, and absent from Git, logs, image and exports | PASS | `m1-final/secret_scan.json`, `m1-final/compose_isolation.json` |
| **Independent Codex review** | `731f495`: PASS for local behaviour. `a2b0d55`: two defects found, both corrected. `c0f4376`: one defect found, corrected. `91c864b`: deadlines PASS, one related defect found, corrected. **`bff5a05`: APPROVED**, 10 of 10 independent checks | [M1_FINAL.md](M1_FINAL.md) |

**Tests:** 213 passed, 0 failed. **Planted bugs:** 56 of 56 caught for the contract corrections (`m1-contract/planted_bugs.jsonl`). For Relay, the first run caught 11 of 12; the weak test was strengthened and now catches the last one (`m1-relay/`). Two review rounds found defects that our own tests had missed. All were reproduced, fixed and covered by tests: [M1_CORRECTIONS.md](M1_CORRECTIONS.md), [M1_FINAL.md](M1_FINAL.md).

## What approval does not cover

- The `factory-contract-check` scenario. It follows once the pipeline is complete (M3).
- Building, testing or deploying a product. That is M2.
- The sandbox.

## Ready to push?

| Point | Status |
|---|---|
| Keys and personal data in all 23 commits | None found |
| Saved official pages | Not in Git, only their index |
| Commit author | All commits carry `Claude-Code`. The owner decides whether that stays (Q20). Changing it later would change every commit id. |
| Remote repository | `yeabsol/delivery-harness`, no branches yet |
| Approval | **Waiting for the coordinator** |

## Carried into M2

1. **Model limits.** Gemini's stronger models allow 20 requests a day each, Groq 100 a day for GPT-OSS 120B. Stages must be spread over models, and requests counted before a run starts. Flash Lite and Gemma have far higher limits and suit simpler tasks, once tested. Figures: [PLAN.md](PLAN.md), "Models on free tiers".
2. **Gemini's speed.** 6 to 85 s for one word, with several timeouts. Fast answers inside a delivery should not depend on it.
3. **Reads must be known.** If the world does not mark read-only services, M2 must list them for each scenario.
4. **Aider's size.** It takes 663 MB and is not in the image yet.
5. **Expired requests** must not start an irreversible action before M2 has a rule for them (D36).
6. **Uncertain operations** stop and wait for a person.
7. **Open questions** for the tutors: Q12 (Wednesday's deadline), Q21 (runs) and Q22 (reads): [OPEN_QUESTIONS.md](OPEN_QUESTIONS.md).

## Costs

None. Only free models were called. The Gemini project has no billing account, and the OpenRouter key's spending limit is 0.

## Interview preparation

In [M1_FINAL.md](M1_FINAL.md), last section: what was built, why it matters, how it works, which requirement it meets, one delivery followed from end to end, and likely questions.

### New: retries with the same `webhook-id`

*What changed?* When Sim Hours gets no answer, it sends the same call again under the same id, with a new timestamp and signature. We used to refuse it as a copy. Now we check it like any other call and return the first result.

*Why does it matter?* The connection can fail after we have done the work. If we refuse the retry, Sim Hours never learns the result. If we run it again, a customer could be refunded twice.

*How does it work?* The first result is stored under the id, on disk. If the first call is still running, the retry waits for it. The same id with different content is refused.

*Where?* `auth.py` and `store.py`. It meets "never act twice on a repeated `webhook-id`; return the first result".

*Why did you get it wrong at first?* An earlier instruction said to reject repeated ids. We had listed it as an open risk (Q11), and corrected it when the official contract settled it.

### New: the Relay transport

*What is it?* With HTTPS, Sim Hours calls us. With Relay, we call Sim Hours and ask "is there anything for me?", like collecting letters from a post box instead of waiting for the postman.

*Why did we need it?* Sim Hours could not reach our address. We found that its request never arrived, while a phone on another network got through. We do not know the exact cause, and we say so.

*What was difficult?* Once we confirm a message, Sim Hours does not send it again. So we write it to disk first and confirm it second. If the laptop crashes in between, the message is still there.

*How was it tested?* One test kills the program at exactly that moment, starts it again, and checks that the order is answered once.

*What did the review find?* Two real defects after all our tests had passed. First, we recognised a call by its content, so a note that mentioned a tool could start it. Now we read only exact, proven fields and refuse the rest. Second, a message that arrived late could be answered too late. Now the time left is shared between all steps, and late work is still finished.

*What did the real platform teach you?* The guide said that deadlines run from `sent_wall_ms`. The first real message had no such field; it had `deadline`. All our tests had passed, because our imitated relay repeated the guide. Now a test compares it with the recorded message.

*What was the last defect?* We knew the deadline, but near its end the network calls went back to their normal 10 s. Now each call gets only the time that is left. A reply that is already late goes through a separate step, so it cannot be confused with an on-time one, and it never repeats the work.

*Why refuse calls you do not recognise?* A wrong guess could pay a refund that nobody asked for. A refusal can be put right.

*Where?* `relay.py` moves the messages. The tools and the storage are the same as for HTTPS.

### Three checks that sound alike

| Check | What Sim Hours does | What it proves | When |
|---|---|---|---|
| **Check health** | One signed `describe`, within 5 s | They can reach us, and the secret is right | Now, to finish M1 |
| **Check contract** | Tests all four tools, repeats and a change order: 9 checks for Relay, 11 for HTTPS, which adds signatures. The world is not real. | Our front door follows the contract | When the pipeline is complete |
| **`factory-contract-check`** | A short practice run of about 5 minutes with a real simulated world | The whole path works: ask, build, deliver, change | After Check contract, before Halden Trail |

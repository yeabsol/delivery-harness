# M1: last corrections and live checks

Follows [M1_CORRECTIONS.md](M1_CORRECTIONS.md). Earlier candidates `71d307d` and `4ff6bb2` and their evidence are unchanged.
Evidence for this round: `evidence/m1-final/`.

Final run: **122 passed, 0 failed, 0 skipped** (`tests.txt`). Planted bugs: **43 of 43 caught** (`planted_bugs.jsonl`). The first run caught 42 (`planted_bugs_first_run.jsonl`): no test covered a change queued before the first release. The code was right, and a test now proves it. The same agent wrote the code, the tests and the planted bugs.

Before the fixes, 10 of the 13 new tests failed on `4ff6bb2` (`reproduction_on_4ff6bb2.txt`). Two of the ten failed only because the `reads` option did not exist yet. The three that passed check that things which already worked still do.

## Correction 1: scenario changes

**Source:** Factory contract v1, Scenario services: "Every call that changes something takes an idempotency_key."

**Confirmed on `4ff6bb2`:** a change whose tool has no key field was sent anyway, and `read_only=True` let a caller mark any such tool as a read. After an uncertain result, the worker sent the operation again, and so did a restart.

| Kind of call | What the harness does now |
|---|---|
| Service with a key field | Needs a key. Every retry sends the same one, also after a restart if the caller derives it the same way. |
| Service without a key field | Sent only if it is known to be a read: the world marks it so, or it is on the `reads` list given when the client is made. The world's marking wins. Otherwise nothing is sent. |
| `view`, `practice_reset` | Sent and repeated freely. |
| `ask_person`, `mark_build_complete`, `report_change_live` | No key is added. The operation is recorded on disk first and never sent twice. A finished one returns its stored answer. |

`read_only=True` is gone. When an outcome is uncertain, the worker stops that order or delivery, keeps the reason, and leaves the operation marked `started` for a later check.

**Files:** `world.py`, `service.py`, `store.py`. **Tests:** the first ten in `tests/test_final_corrections.py`. PASS.

**Limitations**
- Nobody can look into an uncertain operation from inside the harness yet. That workflow belongs to a later milestone.
- If the world marks nothing, the reads of each scenario must be put on the `reads` list, or those calls are refused. M2 must do this from the world's own tool descriptions. A change put on the list by mistake would be sent without a key.
- An order whose single question got an uncertain answer stops. M2 may want to carry on without that answer.
- Apps make their own service calls from M2 on, and must use this client or the same rules.

## Correction 2: the run of a delivery

**Source:** final page, `deliveries/`: the deliveries of each submitted run.

**Confirmed on `4ff6bb2`:** as soon as a change from another run was queued, new deliveries were filed under that run, although the first run's version was still serving.

**Now:** a delivery belongs to the run whose release was live when it arrived, or to the product's first order before any release. It is stored once, on arrival. Repeats, restarts and later releases do not change it.

**Files:** `store.py`. **Tests:** `test_a_queued_order_does_not_move_deliveries_to_its_run` (before any release, in flight, pending approval, after a restart, after the release, exact repeats), `test_a_change_queued_before_the_first_release_does_not_move_deliveries_either` and `test_a_change_within_the_same_run_changes_nothing`. PASS.

**Limitation:** Q21 stays open. `deliver` carries no run id, so if one product really spans two runs, a late approval from the first run that arrives after the second run's release is filed under the second.

## Live checks

| Check | Status | Result |
|---|---|---|
| GitHub repository, issue, commit, push, verify | **PASS** | Account `yeabsol-harness`, private synthetic repository. `github.json` |
| Gemini | **PASS, unreliable** | Right answers when it answers, but slow: 6 to 85 s for one word, several 60 to 90 s timeouts and one "high demand" 503. `gemini_diagnosis.json`, `models_attempt_*.json` |
| Groq | **PASS** | About 0.2 to 0.6 s. The key allows 100 requests a day and 8,000 tokens a minute for GPT-OSS 120B. |
| OpenRouter backup | **PASS** | Nemotron 3 Ultra (free) answered in 2.6 s. GLM 5.3 (free) was rate limited. The key's spending limit is 0. `openrouter_*.json` |
| Distinct builder and examiner | **PASS** | `gemini-3.6-flash` and `gpt-oss-120b` on the fourth attempt (`models_attempt_4.json`); `qwen3.8-27b` and `gpt-oss-120b` on the first (`models_groq_pair.json`) |
| Aider unattended with a real model | **PASS** | Wrote a small function that passed checks it was not shown: 26 s with Qwen on Groq, 285 s with Gemini. `aider_live_*.json` |
| Fixed HTTPS address | **PASS** | Same address after the harness was killed and the tunnel restarted. `ngrok_*.json` |
| Reached from another network, health check | **PASS** | Owner's phone on mobile data. The log shows an outside request answered 200, but cannot prove it was the phone. `external_owner_check.json` |
| Reached from another network, signed MCP call | **NOT TESTED** | The script is ready and rehearsed; it needs a second connection: `scripts/verify_external_signed.py` |
| Each container holds only its own credentials | **PASS** | `compose_isolation.json`, and real containers in `secret_scan.json` |
| No real credential in Git, logs, image, database or exports | **PASS** | `secret_scan.json` |

Only models that are free on their provider's price page were called, as found on 15 Dec 2026. The owner confirmed in AI Studio that the Gemini project has no billing account. Its limits are in `gemini_account_limits.json`.

**What this means for M2:** Gemini's free tier was too slow today to rely on inside a 60 or 120 s deadline. Groq is fast, but its daily and per-minute limits are small. Aider's test was one tiny file, so it does not show that a whole product can be built within these limits.

**Correction to an earlier report:** the HTTP 403 from Cloudflare was described as coming from another machine. That client also ran on this laptop.

## Independent verification

Codex tested the archived `731f495` implementation in offline Linux/amd64 Docker. All 122 tests passed. Each of the 43 reported mutations was applied in isolation and caught by its named test. Five independent checks also passed, covering the scenario-mutation refusal, the retired per-call read-only override, approval attribution while a change is queued, and preservation of the original run and answer through a switch and restart.

Local corrections pass. The signed fixed-HTTPS check from a separate network is still open. The GitHub, provider and coding-adapter results above are recorded live probes.

## Interview preparation

For the owner. Read it aloud once and put it in your own words.

**In one sentence:** M1 authenticates and records Sim Hours calls, preserves the first delivery answer on retries, and provides the interfaces the automated build will use in M2.

| What was built | Why it matters | How it works | Requirement | Where |
|---|---|---|---|---|
| Front door with four tools | Sim Hours can only reach us through it | `describe`, `submit_order`, `order_status` and `deliver` over MCP. An order is saved and answered at once; the work continues in the background. | Brief, capability 1 | `server.py`, `service.py` |
| Signature check | The address is public, so anyone could call it | The exact bytes are signed with a shared secret. A wrong signature, a timestamp more than 5 minutes off, or a used id is refused. | Tutor's Standard Webhooks rule | `auth.py` |
| Same request, same answer | A repeat must not pay a customer twice | The first answer is stored under product and request id. A repeat reads it back. | Brief, capability 7 | `store.py` |
| Restart recovery | A restart mid-shift must preserve requests and their first answers | The harness stores accepted work and the first delivery answer in SQLite. It resumes eligible unfinished work and preserves uncertain outcomes for review. | Exactly-once rule | `store.py`, `service.py` |
| Version on every delivery | Graders check which version served each request | The version is saved when handling starts, so a later switch cannot change it | Brief, capability 7; code rubric, row 15 | `service.py` |
| Safe calls to the world | A 503 does not prove that a refund failed | Retries reuse one key. A change without a key is not sent. A one-time operation is recorded before it is sent. | Scenario services rule | `world.py` |
| Two separate tokens | Practice and live systems must not mix | Each client is made with one token only | Brief, the two tokens | `world.py` |
| Harness's own GitHub identity | Product work must come from the harness, not a person | A separate account creates the repository, issue and commit. Each commit names its issue and run. | Brief, capability 3; confirmed by the project manager | `forge.py` |
| Automatic records | Graders recompute our figures from files | The running harness writes one file per run and product, and a command compares them with the database | Ledger and deliveries | `evidence.py` |

**Follow one delivery.** Sim Hours sends a signed call. The signature and id are checked. The request is saved with its run. The live version is looked up and noted. The app handles it. The answer is stored and returned. If time runs short, the answer is `deferred` and the work goes on. A repeat gets the stored answer. *Today the app is a stand-in; real ones come in M2.*

**Questions you may get**

- *How do you know it works?* 122 tests pass. We also planted 43 bugs on purpose and the tests caught them all, after the first try missed one and showed us a missing test.
- *What went wrong?* Independent reviews found real defects after our own tests had passed. One example: a slow request handled by version 1 was recorded as version 2 after a switch.
- *Why two different models?* If one model both builds and checks, it can repeat its own misunderstanding.
- *What remains to be verified?* Product generation and examiner isolation are later milestones. The official contract check and signed access from a separate network have yet to be demonstrated. The live model probes establish access, and M2 will measure whether the selected models can build a complete product within quota.
- *Did you write the code?* Say it as it is: Claude Code wrote it, Codex reviewed it, ChatGPT coordinated, and you decided and can explain it.

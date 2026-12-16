# Progress

Evidence decides status. Times are real; UTC unless marked EAT.

## M1 Foundation: COMPLETE, closed by the coordinator on 16 December

Started 15 Dec 00:27 EAT. Local work finished 15 Dec about 01:40 EAT. Target 14:00 EAT.
The first Codex review of `71d307d` found defects. The corrections the coordinator approved were made on 15 Dec, 07:41 to about 08:10 EAT: [M1_CORRECTIONS.md](M1_CORRECTIONS.md).
The last two corrections and the live checks were done the same day, 12:52 to about 14:00 EAT: [M1_FINAL.md](M1_FINAL.md).
Codex independently verified the local corrections in `731f495`. GitHub, model and coding-adapter results below are recorded live probes.
The official contract was published later the same day. Its five differences were corrected in `01e2426`, 19:20 to about 20:30 EAT: [CONTRACT_V1_GAPS.md](CONTRACT_V1_GAPS.md). **M1 was closed on 16 December**: Check health and Check contract (9 of 9) passed on `bff5a05`. Relay was added in `a2b0d55`, 20:21 to about 20:30 EAT: [RELAY.md](RELAY.md).

| # | Acceptance criterion | Status | Evidence |
|---|---|---|---|
| 1 | Local simulator passes against a public HTTPS address | PASS (temporary address) | `evidence/m1/public_https_before_restart.json` |
| 2 | Bad signatures, changed bodies, missing headers and stale or future timestamps are refused | PASS | `evidence/m1/tests.txt`, `tests/test_authentication.py` |
| 3 | Repeated `webhook-id` returns the first result, also when simultaneous and after a restart; another request under the same id is refused | PASS | `tests/test_contract_v1.py`, `evidence/m1-contract/public_after_kill.json` |
| 4 | Repeated and simultaneous orders are one order | PASS | `test_repeated_orders_are_one_order`, `test_several_connections_agree_on_one_order_and_one_webhook` |
| 5 | Repeated and simultaneous requests give the first answer and version, and run the app once | PASS (stand-in app) | `test_repeated_request_returns_the_first_result_and_version`, `test_simultaneous_repeats_run_the_app_once` |
| 6 | State survives a killed process | PASS | `test_orders_and_answers_survive_a_killed_process`, `public_https_after_kill.json` |
| 7 | Four tools available; control answers within 5, 10 and 5 s | PASS (under 1 s each) | `public_https_before_restart.json` |
| 8 | Orders run in the background; no order is live without its own release | PASS | `tests/test_front_door.py`, `tests/test_store.py` |
| 9 | Factory and app tokens stay separate; retries keep their key and are limited | PASS (synthetic world) | `tests/test_world.py` |
| 10 | No secrets in logs, image or Git | PASS | `tests/test_models_and_secrets.py`, `evidence/m1/secret_scan.txt` |
| 11 | Container starts on linux/amd64, honours `PORT` and the work directory, keeps its data | PASS | `evidence/m1/container.txt` |
| 12 | Repository, issue, commit, push and check | PASS | Local remotes: `tests/test_forge.py` |
| 13 | The same on GitHub with the machine account | PASS | `evidence/m1-final/github.json` |
| 14 | Two different live models answer, with tokens, time and quota recorded | PASS | `evidence/m1-final/models_attempt_4.json`, `models_groq_pair.json`. Gemini was slow and often timed out. Gemini reports no quota. |
| 15 | Coding harness runs unattended | PASS (one small file) | Aider 0.86.2 with real Groq and Gemini models: `evidence/m1-final/aider_live_*.json` |
| 16 | Fixed public address | PASS | `evidence/m1-final/ngrok_before_kill.json`, `ngrok_after_kill.json` |
| 17 | Official Sim Hours Check health (replaces the manual test from another network) | PASS | HTTPS: FAIL, `endpoint_unreachable`, no request reached the laptop: [HEALTH_CHECK_DIAGNOSIS.md](HEALTH_CHECK_DIAGNOSIS.md). **Relay: PASS**, 832 ms, 15 Dec 22:51:18 EAT (`evidence/m1-relay-live/`). |
| 18 | Serving version, token consistency, private storage, safe retries, Origin, separate service credentials, automatic evidence | PASS | [M1_CORRECTIONS.md](M1_CORRECTIONS.md), `evidence/m1-corrections/` |
| 19 | Scenario changes without a key are refused; uncertain operations are not repeated; deliveries keep their run | PASS | [M1_FINAL.md](M1_FINAL.md), `tests/test_final_corrections.py` |
| 20 | Independent Codex review | PASS | `731f495`: PASS for local behaviour, see [M1_FINAL.md](M1_FINAL.md). `a2b0d55`: 179 tests and all planted bugs confirmed, but two defects found; corrected in `c0f4376`, where one deadline defect remained; corrected in `91c864b`, where the deadlines passed and one related defect was found; corrected in `bff5a05`: **APPROVED** on 16 December, 10 of 10 independent checks. |
| 21 | Published Factory contract v1, as far as M1 covers it | PASS (our own tests) | [CONTRACT_V1_GAPS.md](CONTRACT_V1_GAPS.md), `evidence/m1-contract/` |

Tests: 213 passed, 0 failed, 0 skipped, with the network off (`evidence/m1-relay-expired/tests.txt`). Planted bugs: 56 of 56 caught for the contract corrections (`evidence/m1-contract/planted_bugs.jsonl`); for Relay 11 of 12 at first, and the last one after a test was strengthened (`evidence/m1-relay/`). Earlier versions also passed all their own tests, and the reviews still found defects, so treat these figures as a check of the tests and not as proof of quality.

### Problems found and fixed during M1

| Problem | Found by | Fix |
|---|---|---|
| The MCP library hid HTTP 503 behind a general error, so outages were not retried | `test_http_503_is_retried` failed | The client records the HTTP status itself |
| Errors from the world came wrapped in nested groups, so callers could not recognise them | `test_refusals_and_bad_tokens_are_not_retried` failed | Errors are unwrapped before they are judged |
| SQLite's side file for run tokens was readable by every user in the container | Looking at the running container | State folder and files are owner-only from creation; test added |
| A Python package download arrived damaged | Hash check | Retried; all hashes are now locked |

### Known gaps

1. **The official contract check has not run.** It follows once the pipeline is complete. The simulator is ours, so it shares our reading of the contract.
2. **Other event kinds are not recognised as repeats.** The contract shows an identity only for tickets and packing reports. M2 must settle the rest from real payloads.
3. **Sim Hours could not reach the HTTPS address;** the cause is not confirmed. [HEALTH_CHECK_DIAGNOSIS.md](HEALTH_CHECK_DIAGNOSIS.md) Relay is the active transport. The fields of a relay call are now known from the relay's own description, but no real call has been seen yet: [RELAY.md](RELAY.md).
4. **No app has been served.** Delivery tests use a stand-in app and release rows written by the tests.
5. **Aider is not in the image.** It takes 663 MB installed, against 391 MB for the whole harness image. To be decided in M2.
6. **Every world call opens a new connection.** Simple and safe across restarts, but slower. Measure it in M2 or M3.
7. **Delivery deadline:** 60 s by default, at most 300 s for a scenario. How an order announces a longer one is not published, so we always answer within 50 s.
8. **`SIMHOURS_GIT_REMOTE` is read but not connected.** Its layout is unknown (Q10).
9. **Free memory on the laptop** was about 2 GB before Docker started. The target before a run is 6 GB.
10. **Free models are a risk.** Gemini often needed over a minute today, and its stronger models allow 20 requests a day each. Groq allows 100 a day for GPT-OSS 120B. Limits: [PLAN.md](PLAN.md), "Models on free tiers".
11. **Uncertain operations wait for a person.** There is no workflow to settle them yet.

## Later milestones

M2: **in progress, not passed**. State, rehearsals a to k and what is open: [M2_STATUS.md](M2_STATUS.md). Development passed to Codex on 16 December: [HANDOVER_TO_CODEX.md](HANDOVER_TO_CODEX.md). M3: the live-change path is written and passes scripted tests only. M4 to M9: not started.

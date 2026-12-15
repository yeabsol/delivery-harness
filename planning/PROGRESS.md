# Progress

Evidence decides status. Times are real; UTC unless marked EAT.

## M1 Foundation: NOT COMPLETE

Started 15 Dec 00:27 EAT. Local work finished 15 Dec about 01:40 EAT. Target 14:00 EAT.
The first Codex review of `71d307d` found defects. The corrections the coordinator approved were made on 15 Dec, 07:41 to about 08:10 EAT: [M1_CORRECTIONS.md](M1_CORRECTIONS.md).
The last two corrections and the live checks were done the same day, 12:52 to about 14:00 EAT: [M1_FINAL.md](M1_FINAL.md).
Codex independently verified the local corrections in `731f495`. The fixed address still needs a signed check from a separate network. GitHub, model and coding-adapter results below are recorded live probes.
The official contract was published later the same day. Five differences must be corrected: [CONTRACT_V1_GAPS.md](CONTRACT_V1_GAPS.md).

| # | Acceptance criterion | Status | Evidence |
|---|---|---|---|
| 1 | Local simulator passes against a public HTTPS address | PASS (temporary address) | `evidence/m1/public_https_before_restart.json` |
| 2 | Bad signatures, changed bodies, missing headers and stale or future timestamps are refused | PASS | `evidence/m1/tests.txt`, `tests/test_authentication.py` |
| 3 | Repeated `webhook-id` returns the first result (official rule since 15 Dec) | FAIL | We answer 409, which was the earlier rule: `evidence/m1-final/contract_v1_check.txt` |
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
| 17 | Public address reached from another network | PARTIAL | Health check: PASS, `evidence/m1-final/external_owner_check.json`. Signed MCP call: NOT TESTED, see known gap 3. |
| 18 | Serving version, token consistency, private storage, safe retries, Origin, separate service credentials, automatic evidence | PASS | [M1_CORRECTIONS.md](M1_CORRECTIONS.md), `evidence/m1-corrections/` |
| 19 | Scenario changes without a key are refused; uncertain operations are not repeated; deliveries keep their run | PASS | [M1_FINAL.md](M1_FINAL.md), `tests/test_final_corrections.py` |
| 20 | Independent Codex review | PASS (local) | `731f495`: 122 tests passed offline, all 43 reported mutations were caught by their named tests, and five independent regression checks passed. See [M1_FINAL.md](M1_FINAL.md). |

Tests: 122 passed, 0 failed, 0 skipped, with the network off (`evidence/m1-final/tests.txt`). Planted bugs: 43 of 43 caught (`evidence/m1-final/planted_bugs.jsonl`). Earlier versions also passed all their own tests, and the reviews still found defects, so treat these figures as a check of the tests and not as proof of quality.

### Problems found and fixed during M1

| Problem | Found by | Fix |
|---|---|---|
| The MCP library hid HTTP 503 behind a general error, so outages were not retried | `test_http_503_is_retried` failed | The client records the HTTP status itself |
| Errors from the world came wrapped in nested groups, so callers could not recognise them | `test_refusals_and_bad_tokens_are_not_retried` failed | Errors are unwrapped before they are judged |
| SQLite's side file for run tokens was readable by every user in the container | Looking at the running container | State folder and files are owner-only from creation; test added |
| A Python package download arrived damaged | Hash check | Retried; all hashes are now locked |

### Known gaps

1. **The official contract check has not run.** It is not released. The simulator is ours, so it shares our reading of the contract.
2. **A valid retry is refused,** because Sim Hours reuses its `webhook-id`. Confirmed; correction pending: [CONTRACT_V1_GAPS.md](CONTRACT_V1_GAPS.md).
3. **No signed call has come from another network yet.** An outside health check passed. `scripts/verify_external_signed.py` makes the signed check once a phone shares its connection by USB. An earlier note said a client on another machine got HTTP 403 from Cloudflare. That was wrong: the client ran on this laptop.
4. **No app has been served.** Delivery tests use a stand-in app and release rows written by the tests.
5. **Aider is not in the image.** It takes 663 MB installed, against 391 MB for the whole harness image. To be decided in M2.
6. **Every world call opens a new connection.** Simple and safe across restarts, but slower. Measure it in M2 or M3.
7. **Halden's 120 s limit** can be set for the whole harness. How an order announces its limit is not published.
8. **`SIMHOURS_GIT_REMOTE` is read but not connected.** Its layout is unknown (Q10).
9. **Free memory on the laptop** was about 2 GB before Docker started. The target before a run is 6 GB.
10. **Free models are a risk.** Gemini often needed over a minute today, and its stronger models allow 20 requests a day each. Groq allows 100 a day for GPT-OSS 120B. Limits: [PLAN.md](PLAN.md), "Models on free tiers".
11. **Uncertain operations wait for a person.** There is no workflow to settle them yet.

## Later milestones

M2 to M9: not started.

# Progress

Evidence decides status. Times are real; UTC unless marked EAT.

## M1 Foundation: NOT COMPLETE

Started 15 Dec 00:27 EAT. Local work finished 15 Dec about 01:40 EAT. Target 14:00 EAT.
The first Codex review of `71d307d` found defects. The corrections the coordinator approved were made on 15 Dec, 07:41 to about 08:10 EAT: [M1_CORRECTIONS.md](M1_CORRECTIONS.md).
Still open: the live checks that need the owner's accounts, and a review of the corrected version.

| # | Acceptance criterion | Status | Evidence |
|---|---|---|---|
| 1 | Local simulator passes against a public HTTPS address | PASS (temporary address) | `evidence/m1/public_https_before_restart.json` |
| 2 | Bad signatures, changed bodies, missing headers and stale or future timestamps are refused | PASS | `evidence/m1/tests.txt`, `tests/test_authentication.py` |
| 3 | Repeated `webhook-id` is refused, also when simultaneous and after a restart | PASS | Same, and `evidence/m1/public_https_after_kill.json` |
| 4 | Repeated and simultaneous orders are one order | PASS | `test_repeated_orders_are_one_order`, `test_several_connections_agree_on_one_order_and_one_webhook` |
| 5 | Repeated and simultaneous requests give the first answer and version, and run the app once | PASS (stand-in app) | `test_repeated_request_returns_the_first_result_and_version`, `test_simultaneous_repeats_run_the_app_once` |
| 6 | State survives a killed process | PASS | `test_orders_and_answers_survive_a_killed_process`, `public_https_after_kill.json` |
| 7 | Four tools available; control answers within 5, 10 and 5 s | PASS (under 1 s each) | `public_https_before_restart.json` |
| 8 | Orders run in the background; no order is live without its own release | PASS | `tests/test_front_door.py`, `tests/test_store.py` |
| 9 | Factory and app tokens stay separate; retries keep their key and are limited | PASS (synthetic world) | `tests/test_world.py` |
| 10 | No secrets in logs, image or Git | PASS | `tests/test_models_and_secrets.py`, `evidence/m1/secret_scan.txt` |
| 11 | Container starts on linux/amd64, honours `PORT` and the work directory, keeps its data | PASS | `evidence/m1/container.txt` |
| 12 | Repository, issue, commit, push and check | PARTIAL | Works with real Git on local remotes: `tests/test_forge.py` |
| 13 | The same on GitHub with the machine account | BLOCKED | No account token: `evidence/m1/github.json` |
| 14 | Two different live models answer, with tokens, time and quota recorded | BLOCKED | No keys: `evidence/m1/models.json` |
| 15 | Coding harness runs unattended | PARTIAL | Aider 0.86.2 edited a file with no input, using an **imitated** model: `evidence/m1/aider_unattended_imitated_model.json` |
| 16 | Fixed public address | BLOCKED | No ngrok token or address |
| 17 | Public address reached from another machine | NOT TESTED | See known gap 3 |
| 18 | Serving version, token consistency, private storage, safe retries, Origin, separate service credentials, automatic evidence | PASS | [M1_CORRECTIONS.md](M1_CORRECTIONS.md), `evidence/m1-corrections/` |
| 19 | Independent Codex review | PARTIAL | `71d307d` reviewed, with defects found. The corrected version is not reviewed. |

Tests: 109 passed, 0 failed, 0 skipped, with the network off (`evidence/m1-corrections/tests.txt`). Planted bugs: 35 of 35 caught (`evidence/m1-corrections/planted_bugs.jsonl`). For `71d307d` the figures were 91 and 22 of 22, and the review still found seven defects in its code and setup. These bugs were chosen by the same agent that wrote the tests, so treat the figure as a check of the tests, not as proof of quality.

### Problems found and fixed during M1

| Problem | Found by | Fix |
|---|---|---|
| The MCP library hid HTTP 503 behind a general error, so outages were not retried | `test_http_503_is_retried` failed | The client records the HTTP status itself |
| Errors from the world came wrapped in nested groups, so callers could not recognise them | `test_refusals_and_bad_tokens_are_not_retried` failed | Errors are unwrapped before they are judged |
| SQLite's side file for run tokens was readable by every user in the container | Looking at the running container | State folder and files are owner-only from creation; test added |
| A Python package download arrived damaged | Hash check | Retried; all hashes are now locked |

### Known gaps

1. **The official contract check has not run.** It is not released. The simulator is ours, so it shares our reading of the contract.
2. **A reused `webhook-id` on a valid retry would be refused** (Q11).
3. **The public address was only reached from this computer**, through Cloudflare's network. A check from another machine got HTTP 403 from Cloudflare, not from the harness: it refuses clients that identify as `Claude-User`. From here, that name was also refused, and six other client names got 200.
4. **No app has been served.** Delivery tests use a stand-in app and release rows written by the tests.
5. **Aider is not in the image.** It takes 663 MB installed, against 391 MB for the whole harness image. To be decided in M2, together with a live model.
6. **Every world call opens a new connection.** Simple and safe across restarts, but slower. Measure it in M2 or M3.
7. **Halden's 120 s limit** can be set for the whole harness. How an order announces its limit is not published.
8. **`SIMHOURS_GIT_REMOTE` is read but not connected.** Its layout is unknown (Q10).
9. **Free memory on the laptop** was about 2 GB before Docker started. The target before a run is 6 GB.

## Later milestones

M2 to M9: not started.

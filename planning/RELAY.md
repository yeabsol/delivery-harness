# Relay transport

15 December 2026. Approved by the coordinator after Check health could not reach the HTTPS address ([HEALTH_CHECK_DIAGNOSIS.md](HEALTH_CHECK_DIAGNOSIS.md)). The cause of that failure is still not confirmed. Code to review: `bff5a05`. It keeps every relay call inside the deadline, corrects two defects Codex found in `a2b0d55`, and reads messages by their published fields. The HTTPS door is unchanged and still works.

## How a message is handled

1. `endpoint_inbox_next` waits up to 20 s for a message.
2. The message is written to `state/relay_inbox.sqlite3`.
3. `endpoint_inbox_ack` is sent while the work starts. Polling goes on meanwhile.
4. The same code as the HTTPS door runs the tool, and the reply is stored.
5. `endpoint_reply` is sent until the relay answers `accepted`, `duplicate`, `expired` or `unknown`.

| If this happens | Then |
|---|---|
| Crash before the acknowledgement | Sim Hours offers the message again after 30 s |
| Crash after the acknowledgement | The stored message is picked up at the next start |
| The reply is lost | It is sent again; the work is not repeated |
| The same `message_id` comes again | It is acknowledged again and gets the stored reply. If it was settled as `expired`, it is ignored: nothing is sent and nothing runs. |
| The same order or request comes in a new message, or over HTTPS | The first result is returned |
| The connection drops | It reconnects, with pauses growing to about 30 s |
| The message arrives late | What is left until the message's `deadline` limits the work, the acknowledgement, the reply, every repeat and every pause. The acknowledgement is sent first, but the reply does not wait for it when time is short. |
| The deadline has passed | No on-time call starts any more. The recovery step sends the stored reply, with 5 s for each try on a new connection, until the relay settles it. It never runs a tool. A delivery that was not started before is stored and done once; its answer is `deferred`, and a retry gets the same answer. |

Relay messages carry no signature. The proof is the relay key, sent only over HTTPS. The inbox file holds run tokens until a reply is settled. It is readable only by the harness, is never exported, and then forgets the content.

## Does Halden Trail support Relay?

Yes, according to the published guide. It lists `factory-contract-check`, `halden-trail` and `larkspur-pantry` for endpoints that Sim Hours calls "over HTTPS or Relay", and the tutors wrote in Slack, next to the opening of Halden Trail, that no public address is needed. The assignment page itself needs a sign-in, so the owner checks it before registering.

## The fields of a message

Source: the relay's own `tools/list`, read on 15 December (`evidence/m1-relay-live/relay_tools_list.json`). The real health check had the same fields (`check_health_structure.jsonl`).

| Kind | Fields | Reply in `output` | What the harness does |
|---|---|---|---|
| All | `message_id`, `run_id`, `kind`, `deadline` | - | - |
| `health` | `tool`, `args` | The tool's output | Answers with `describe` |
| `call` | `tool`, `args` | The tool's output | Runs the tool. Any other form is refused with `unrecognized_call`. |
| `webhook` | `type`, `webhook_id`, `body` | `{}` | Keeps it and answers `webhook_not_supported`, until an app can act on it (M2). `{}` would claim that it was handled. |
| `probe` | `request` | `{status, body}` | Answers `probe_not_supported`. See limit 2. |

An answer may be `error` with a `code` instead. Codes have small letters, digits, `_` and `.`; ours fit.

**Deadline.** `deadline` is a date and time in UTC with microseconds, such as `2026-12-15T19:51:22.552000+00:00`. It came 4.88 s after the message arrived, which fits the 5 s of `describe`. **The real message has no `sent_wall_ms`**, although the guide says that deadlines run from it. It has `sent_at`, `deadline_ms` and `delivery`, which are not described, so the harness does not read them. Up to `ea1296b` the harness looked only for `sent_wall_ms` and would have counted from the arrival. Now it uses `deadline`, and never more than the contract's time after arrival.

## Limits

1. **No real `call` has been seen yet.** Its fields come from the official description and match the real health check. Check contract will be the first real proof.
2. **`probe`:** the form of the answer is known, but not the fields of `request`, the type of `body`, or what is being probed. The harness refuses instead of inventing a status. To be settled in M2, when an app exists.
3. **Webhooks** are not acted on before M2.
4. **The tests use an imitated relay** that we wrote. A test compares its fields with the recorded real message.
5. **A lost connection can cost a deadline.** The connection dropped twice on 15 December, at 19:45:47 and 19:53:49 UTC, and was back after 8 and 2 seconds. This laptop was busy with other work both times; the cause is not proven. A message that was handed out on a lost poll comes again only after 30 s, which is too late for the 5 s and 10 s tools. Run nothing heavy on the laptop during a check or a run.
6. **The laptop's internet connection** is needed throughout a run.

## Registration and Check health

1. Sim Hours → My agents → Endpoints → New endpoint: contract `factory@1.0.0`, transport **Relay**, no URL.
2. Save the key, which is shown once: `python scripts/save_signing_secret.py`. The input is hidden, and the file is ignored by Git.
3. Wait until the harness log says `relay connected`. No restart is needed.
4. Only then press **Check health**. It has a daily limit, which Check contract shares.

## The two corrected defects

| Codex's finding in `a2b0d55` | Reproduced | After the correction |
|---|---|---|
| An unrelated field hides a real call | Yes | Unrelated fields are ignored: `test_unrelated_fields_do_not_hide_a_call` |
| Unrelated content starts a tool | Yes, `deliver` would have run | Refused, with 14 other layouts tested: `test_nothing_else_starts_a_tool` |
| A delivery that arrived after 59.15 s was answered after its 60 s | Yes: 61.64 s | 59.73 s |
| A health check that arrived late was answered after its 5 s | Yes: 5.12 s, after arriving at 4.1 s | 4.73 s |

The times come from the same script, with 0.4 s for each call to the relay. Codex's own arrival time of 4.6 s is in `test_a_reply_at_the_last_moment_is_still_in_time`, with 0.25 s for each call. If a single call to the relay takes longer than the time that is left, no correction can help.

## The deadline defect in `c0f4376`

| Codex's case | Before | Now |
|---|---|---|
| 120 ms left | The reply got 10 s | At most the time left: 0.11 s |
| Deadline passed | The acknowledgement and the reply got 10 s | No acknowledgement. The reply goes to the recovery step: 5 s. |

Same script before and after: `evidence/m1-relay-deadline/`. Eight of eight bugs planted in these safeguards were caught.

Codex then found in `91c864b` that an expired message got a new acknowledgement and reply when it was offered again. Reproduced, and corrected in `bff5a05`: `evidence/m1-relay-expired/`.

## What Check contract can start

Nothing real. M1 has no build pipeline and no app: the server does not load the GitHub or model code, and an order stays `queued`. `test_a_contract_check_cannot_start_a_model_a_repository_or_a_world_call` sends an order, its repeat, a change and deliveries.

**Expect `deliver` to answer `rejected`**, because no product is live. That fits the schema, but whether the check accepts it is not known (Q16). The synthetic orders stay in the records. They are finished work, so M2 will not pick them up by itself.

## Evidence

| What | Result | Where |
|---|---|---|
| Full suite, network off | 213 passed | `evidence/m1-relay-expired/tests.txt` |
| A process really killed at the acknowledgement | Answered after the restart, one order | `test_a_process_killed_at_the_acknowledgement_answers_after_its_restart` |
| Planted bugs | Earlier: 12 of 12 after one test was strengthened. For the corrected safeguards, a new set of 12: first 10 of 12. The two misses were weak tests, not faults in the code; both tests were strengthened, and the bugs are now caught. The "acknowledged before kept" bug was also repaired and run again, because in the first run it broke the program instead of changing the order. | `evidence/m1-relay/`, `evidence/m1-relay-corrections/planted_bugs_affected.jsonl`, `planted_bugs_missed_then_caught.jsonl` |
| HTTPS door through ngrok | PASS | `evidence/m1-relay-corrections/https_still_works.json` |
| Real relay without a valid key | 401, as expected | Checked 17:21 and 17:29 UTC |
| **Official Check health over Relay** | **PASS**: 832 ms of 5,000, 15 December, 22:51:18 EAT. It ran on `src/` as in `ea1296b`; it has not been repeated on `bff5a05`, but the health answer is the same. | `evidence/m1-relay-live/official_check_health.json`, `harness_log_check_health.txt` |
| Planted bugs in the changed safeguards | 8 of 8. One had to be planted again, because the first version changed nothing. | `evidence/m1-relay-live/planted_bugs.jsonl`, `planted_bug_probe_again.jsonl` |

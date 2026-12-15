# Official Factory contract v1: reconciliation

15 December 2026. Sources: the official page, Practice → Help → "Factory contract v1 & schema guide" (`simhours.10academy.org/practice/help/factory-contract`), and the tutors' Slack message of the same day. Compared first with `731f495`; corrected in `01e2426`.

## Differences found and corrected

Evidence paths start from `evidence/`. Before: `m1-final/contract_v1_check.txt`. Of the 27 new tests, 17 fail on the old code (`m1-contract/new_tests_on_731f495.txt`) and all pass now.

| # | Contract | Before | Now |
|---|---|---|---|
| 1 | A retry of `submit_order` or `deliver` keeps its `webhook-id`, with a new timestamp and signature. Return the first result. | Refused with 409 | Returns the first result. Rules below. |
| 2 | `order_status.release` is a string | An object | The version, such as `"1.0.0"` |
| 3 | A repeated `ticket.created` has a new `request_id` | Not recognised | Recognised by `ticket_id`; a packing report by job and week |
| 4 | `deliver.summary` has at most 2,000 characters | No limit | Shortened; the work still counts |
| 5 | `mark_build_complete` is idempotent per run | Stopped for a person after a lost answer | Repeated safely |

Optional outputs without a value are now left out. Before, they were sent as `null`, which the contract does not mention.

### How a repeated `webhook-id` is handled

1. Every request passes the signature and 5-minute checks first. A known id opens nothing.
2. The first tool call with an id runs. Its result is stored under that id and survives a restart.
3. A retry gets the stored result. If the first call is still running, the retry waits for it. The first call goes on even when its caller has disconnected.
4. The same id with a different request is refused with 409, and nothing runs. `virtual_now`, `world` and `model_gateway` are not compared, because a retry may carry a later clock or fresh tokens.
5. An error is not stored, so a retry may try again. If a restart cuts a call off, its retry runs it again, and the `order_id` or `request_id` keeps it from happening twice.
6. Handshake and listing messages cannot cause any action, so they are answered each time. It therefore does not matter whether they share an id with the tool call.

## Already satisfied

| Requirement | Evidence |
|---|---|
| Tool names and required inputs | `test_handshake_listing_and_call_work_with_one_id_or_several` |
| `initialize`, `notifications/initialized`, `tools/list`, `tools/call`, all signed | Same test |
| Signature formula, 5-minute limit | `tests/test_authentication.py` |
| Deadlines: `describe` 5 s, `submit_order` 10 s, `order_status` 5 s | Under 2 s each through ngrok: `m1-contract/public_before_kill.json` |
| `deliver` 60 s | The harness answers within 50 s: `test_answer_budget_stays_inside_the_deadline` |
| One result per `order_id` and per `request_id` | `tests/test_front_door.py` |
| `webhook_secret`, `inbound_secret` and both tokens kept apart from the records | `test_the_published_world_object_is_kept_without_its_secrets` |
| One open run per endpoint | Sim Hours enforces it. The harness needs no change, because each order keeps its own run and tokens. |
| Factory and app tokens separate | `tests/test_world.py` |

`ask_person` and `report_change_live` are still sent once, because the contract does not say they may be repeated.

## Later milestones

| Requirement | Milestone |
|---|---|
| Read service schemas from `tools/list` for each run, and list the reads if the world does not mark them | M2 |
| Discovery with `view` and `ask_person` (500 characters, specific questions) | M2 |
| Do not depend on `world.mcp_url` during Check contract, where it is not real | M2 |
| Release reporting: `mark_build_complete` with `product_id`, version, repository, commit, image digest, webhook and health addresses | M2 |
| The app's webhook receiver: verify with `webhook_secret`, remove duplicates by `webhook-id` and event id, handle `approval.decided` and `refund.settled` | M2 |
| Use `virtual_now` for dates; treat customer text as data; read the ticket's top-level `text`; channel names without `#`; Halden amounts in cents | M2 |
| Act on the duplicate mark that the harness passes to the app | M2 |
| Change order: build beside the live version, switch without losing deliveries, then `report_change_live` | M3 |
| Check contract, then the `factory-contract-check` scenario, then Halden Trail | M3, once the pipeline is complete |
| Progress messages to `inbound_url` | Optional |
| Relay | Added in M1: [RELAY.md](RELAY.md) |

## Transport and the exit check

The laptop stays. Relay became the active transport after Sim Hours could not reach the HTTPS address: [RELAY.md](RELAY.md). Sim Hours' **Check health** replaces the manual test from another network, because it sends a signed `describe` from outside. The waiting USB test ended by itself at its time limit without finding a phone. It is kept as incomplete: `m1-final/external_signed.json`, result BLOCKED.

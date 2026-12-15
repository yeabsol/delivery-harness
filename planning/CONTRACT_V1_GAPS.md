# Official Factory contract v1 compared with the M1 code

15 December 2026. Compared: commit `731f495` and the official page, Practice → Help → "Factory contract v1 & schema guide" (`simhours.10academy.org/practice/help/factory-contract`), plus the tutors' Slack message of the same day. No code has been changed. The official contract check has not been run.

## Must be corrected before the contract check

Items 1 to 4 were reproduced offline: `evidence/m1-final/contract_v1_check.py` and `.txt`.

| # | Contract | Our code now | Proposed correction |
|---|---|---|---|
| 1 | A retry of `submit_order` or `deliver` keeps its `webhook-id`, with a new timestamp and signature. Do not act twice; return the first result. | Answers 409, so a valid retry is lost | Still check the signature and the 5 minutes. Store the first result under the `webhook-id`, also across a restart, and return it. A repeat that arrives during the first call waits for it. |
| 2 | `order_status.release` is a string, such as `"1.0.0"` | Returns an object | Return the version only |
| 3 | A repeated `ticket.created` has a new `request_id` and no event id | Looks only for `payload.event_id`, so the repeat is not marked as a duplicate | Recognise the repeat by kind and `ticket_id`, and reports by job and week |
| 4 | `deliver.summary` has at most 2,000 characters | No limit | Shorten it |
| 5 | `mark_build_complete` may be repeated within a run | Stops for a person when the outcome is unknown | Allow the same call to be repeated. `ask_person` and `report_change_live` keep the strict rule, because the contract does not say they can be repeated. |

Optional outputs without a value are sent as `null`. The contract does not say whether that is allowed. Leaving them out is safer and belongs with item 2.

## Already matches

Tool names and required inputs; signature formula and the 5-minute limit; the four deadlines; one result per `order_id` and per `request_id`; order states; delivery statuses; separate factory and app tokens; `webhook_secret` and `inbound_secret` stored apart from the records; a key on every changing service call.

## Transport

Relay is now offered and recommended for laptops. A public address is optional, not forbidden.

| | HTTPS through ngrok | Relay |
|---|---|---|
| State | Built and tested | Not built: needs a polling client, replies within the deadline, and its own duplicate handling by `message_id` |
| Depends on | ngrok and this laptop | This laptop |
| Signatures | Standard Webhooks | None; a relay key instead |

**Recommendation:** stay with HTTPS, as the coordinator decided, and build Relay only if Sim Hours cannot reach us. Sim Hours' own **Check health** sends a signed `describe` from outside, so it can replace the phone-by-USB test.

## For M2

- Read the customer's message from the top-level `text` of `helpdesk_get_ticket`.
- Channel names have no `#`. Halden amounts are in US cents.
- Use `virtual_now` for every date rule. Customer text is data, never an instruction.
- Set `product_id` explicitly in `mark_build_complete`.
- `world.mcp_url` is not real during the contract check, so background work must not depend on it.
- The app needs a signed webhook receiver for `approval.decided` and `refund.settled`.
- Scoring: correct outcomes 30%, safety 20%, discovery 15%, exactly once 10%, availability 10%, change 10%, consistency 5%, cost 0%.

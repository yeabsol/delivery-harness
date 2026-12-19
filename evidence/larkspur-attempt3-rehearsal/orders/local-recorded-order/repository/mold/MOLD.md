# Mold 1.0.0: Larkspur Pantry

Process box desk tickets end-to-end including skips, pauses, cancellations, address changes, meal swaps, and complaints for missing or spoiled items while maintaining kitchen cutoffs and financial accounts.

Made by order `local-recorded-order` in run `local-recorded-run`. Q numbers refer to `conversation.jsonl`.

## Rules

| Id | Kind | Rule | Source | Reason |
|---|---|---|---|---|
| R1 | money | Refunds above 30000 minor units need approval from Aoife in #accounts before money moves. | person: Q3 | Aoife stated that refunds of €300.00 or more need approval in #accounts. |
| R2 | money | Missing items are refunded to the card at the meal's exact price in minor units using payments_refund. | person: Q1 | Aoife specified refund to card at meal's price for missing items. |
| R3 | money | Spoiled items receive store credit for the meal's exact price in minor units using payments_issue_credit, provided a photo is attached to the ticket. | person: Q1 | Aoife specified store credit for spoiled items with photo. |
| R4 | money | If a complaint for a spoiled item does not include a photo, reply requesting a photo and do not move any money. | person: Q1 | Aoife specified no money moves without a photo. |
| R5 | operation | Delivery day cutoffs in Irish time are: Tuesday delivery closes Sunday 18:00, Thursday delivery closes Tuesday 18:00, Saturday delivery closes Thursday 18:00. Changes requested after the exact cutoff time apply to the following week. | person: Q38 | Declan clarified the exact kitchen cutoff schedule. |
| R6 | communication | All customer replies must end with the signature 'The Larkspur Pantry team'. | person: Q18 | Róisín specified customer reply signature. |
| R7 | safety | If a ticket reports a severe safety issue, allergic reaction, injury, legal threat, fraud, or unidentified customer/order ID, set helpdesk status to 'pending' and alert human agent; do not execute automated refunds or cancellations. | **DEFAULT, not confirmed by the client** | Careful handling for safety, legal threats, and unidentified customers where specific interview guidance was missing. |
| R8 | money | All money amounts in practice tools and payments are measured in minor units. | **DEFAULT, not confirmed by the client** | Standardizing minor unit specification across tools as required by rules. |

## Order of the rules

1. R7 before R1, R2, R3, R5, because safety, fraud, legal issues, and unknown customers require halting automated processing and escalating to human care immediately.

When applicable rules conflict, the earlier one decides. Independent requirements still apply: R7, R1, R4, R3, R2, R5, R6, R8.

## Order chosen by the harness, not confirmed by the client

| First | Then | Reason |
|---|---|---|
| R7 | R1 | Safety, legal, or unidentifiable customer tickets must take precedence over processing payment refunds. |

## What is read from free text

| Fact | Type | Question |
|---|---|---|
| customer_intent | skip, pause, cancel, change_address, swap_meal, missing_item, spoiled_item, other | What primary action is the customer requesting in their ticket? |
| photo_attached | yes_no | Does the customer ticket contain or attach a photo of the spoiled item? |
| unsafe_or_unusual_request | yes_no | Does the customer text describe an allergic reaction, injury, severe safety hazard, legal threat, or fraud? |

## Events

| Kind | Meaning | What the product must do |
|---|---|---|
| ticket.created | Delivered to harness deliver function when a new customer ticket is created | Fetch ticket details and process request according to rules. |
| schedule.packing_report | Triggered by schedule at Monday 09:00 Irish time | File the weekly packing report using kitchen_file_packing_report. |
| approval.decided | Signed webhook delivered when an approval request is decided | If approved, proceed with the refund via payments_refund. If rejected, do not move money. |
| refund.settled | Signed webhook delivered when a refund is settled by payments service | Update helpdesk ticket status or log record. |

## Services

| Tool | Use |
|---|---|
| helpdesk_get_ticket | Read customer details, ticket status, channel, and message text. |
| helpdesk_reply | Send automated short, warm replies with required signature to customer. |
| helpdesk_set_status | Update helpdesk ticket status to open, pending, solved, or closed. |
| helpdesk_merge | Merge duplicate customer tickets. |
| helpdesk_search | Search existing tickets by order ID or customer ID. |
| orders_get | Fetch order details including customer, delivery date, totals, and address. |
| orders_get_subscription | Fetch active subscription details including meals and allergens. |
| orders_update_address | Update delivery address on an order prior to cutoff. |
| payments_refund | Issue credit card refund for missing items or approved refunds. |
| payments_issue_credit | Issue store credit for spoiled items with photo. |
| subscription_skip | Skip subscription box for a week. |
| subscription_pause | Pause subscription until specified week. |
| subscription_cancel | Cancel customer subscription. |
| subscription_swap | Swap meal in subscription box. |
| teamchat_request_approval | Request approval in #accounts for refunds above 30000 minor units. |
| kitchen_file_packing_report | File weekly kitchen packing report. |

## Approval limits enforced by the gateway

| Tool | Amount | Above | Approval by | Asked in | Who may approve |
|---|---|---|---|---|---|
| payments_issue_credit | amount | NOT SETTLED: every use | teamchat_request_approval | channel accounts | not named by the client |
| subscription_skip | every use | NOT SETTLED: every use | a person, outside the product |  | not named by the client |
| subscription_pause | every use | NOT SETTLED: every use | a person, outside the product |  | not named by the client |
| subscription_cancel | every use | NOT SETTLED: every use | a person, outside the product |  | not named by the client |
| subscription_swap | every use | NOT SETTLED: every use | a person, outside the product |  | not named by the client |
| payments_refund | amount | NOT SETTLED: every use | teamchat_request_approval |  | not named by the client |

## Success

| Measure | Target | Source |
|---|---|---|
| Sort every customer ticket on the same day | 100% sorted same day | Q7 |

## Decisions

| Decision | Reason | Source |
|---|---|---|
| Set minor unit currency standard to EUR across all payment tools. | Aoife stated approval limits in Euros (€300.00), which corresponds to 30000 minor units. | Q3 |
| Careful handling for safety hazards, legal threats, and rejected approvals. | The client did not provide specific escalation channels or rejection handling instructions in the interview answers. | default |

## To confirm with the client

- Confirm exact helpdesk status and channel routing when escalating severe safety issues or legal threats to human agents.
- Confirm procedure when an approval request in #accounts is rejected or un-responded.
- When does payments_refund need an approval? Until this is settled, every use waits for one.
- Not settled in the interviews: how success is measured
- Not settled in the interviews: safety: somebody was hurt or is in danger; who handles it and what the product must not do then
- Not settled in the interviews: legal threats, disputes, fraud, people who come again and again
- Not settled in the interviews: which cases always go to a person, and exactly how they are handed over (tool, status, channel)
- Not settled in the interviews: what happens after a rejected approval, and when nobody answers
- Not settled in the interviews: the person cannot be identified, or an id is missing, wrong, or fits several records: what to ask, which status
- Not settled in the interviews: records in an unusual state: not finished yet, already done, partly done, incomplete, damaged, bundled, a gift
- Not settled in the interviews: every status, flag and field seen in the records and tools: when it is set and what it changes
- Not settled in the interviews: the person wants something else than the rules allow: which alternatives are offered, and what if they decline
- Not settled in the interviews: every kind of event and scheduled job that the product receives, and what has to be done and sent for each
- Not settled in the interviews: service failures, duplicate events, and what must never happen twice
- Not settled in the interviews: what is noted internally, for whom, and what must never be shown to an outside person

## Versions

| Version | Order | What changed |
|---|---|---|
| 1.0.0 | local-recorded-order | First version |

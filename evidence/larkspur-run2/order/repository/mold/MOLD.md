# Mold 1.0.0: Larkspur Pantry

The product manages box desk tickets for Larkspur Pantry, handling skips, pauses, cancellations, address changes, meal swaps, and missing or damaged item claims while adhering to delivery cutoffs, allergen safety, and payment approval rules.

Made by order `larkspur-order-1` in run `01a28f53-3ac0-7180-91ec-48b61045126e`. Q numbers refer to `conversation.jsonl`.

## Rules

| Id | Kind | Rule | Source | Reason |
|---|---|---|---|---|
| R1 | operation | Delivery cutoffs in Irish time (Europe/Dublin) are: Tuesday boxes close Sunday 18:00 (included), Thursday boxes close Tuesday 18:00 (included), Saturday boxes close Thursday 18:00 (included). Any box change, skip, pause, or address change requested after the cutoff applies to the following week. | person: Q3 | Declan specified exact packing cutoffs per delivery day and stated that changes after cutoff apply to the following week. |
| R2 | operation | The 'Changing your box' policy document's mention of 48 hours is out of date and must be ignored. | person: Q3 | Declan explicitly stated the policy document text of 48 hours is out of date. |
| R3 | money | Refunds of €300.00 or more need Aoife's approval in #accounts before money moves. | person: Q6 | Aoife stated that refunds of €300.00 or more need her approval in #accounts. |
| R4 | money | The price of one item was not seen in any real record. If a rule requires the price of an individual item to refund or credit, move no money and pass the case to a person. | person: Q9 | WHERE AMOUNTS STAND IN THE REAL RECORDS dictates that if single item prices are not in a field, no money moves and a person handles it. |
| R5 | safety | Never pack a meal containing an allergen specified in the customer's account. | document: allergens | Allergens document states we never pack a meal containing a customer's specified allergen. |
| R6 | operation | Missing or damaged items must be reported within 7 days (7 days included) of delivery to be eligible for a card refund. | document: changes | Policy document states missing or damaged items must be reported within 7 days. |
| R7 | safety | If customer text requests something unsafe or unusual, or states safety or harm issues, do not execute automated system updates; set ticket status to open and route to a person. | **DEFAULT, not confirmed by the client** | Careful handling for unsafe or unusual requests. |
| R8 | operation | If an unhandled money movement tool has no explicit approval limit defined, block automated execution and wait for manual approval. | **DEFAULT, not confirmed by the client** | Careful handling of unquoted money moving tools. |

## Order of the rules

1. R7 before every other rule, because safety or unusual issues take priority over automated operations.
2. R4 before R3, because if individual item pricing is unavailable, money cannot be calculated or moved automatically.

When applicable rules conflict, the earlier one decides. Independent requirements still apply: R7, R4, R5, R6, R1, R2, R3, R8.

## Order chosen by the harness, not confirmed by the client

| First | Then | Reason |
|---|---|---|
| R7 | R1 | Unsafe or unusual requests are assigned to a person before applying cutoff logic. |
| R4 | R3 | Missing line item pricing forces manual handover before evaluating refund approval thresholds. |

## What is read from free text

| Fact | Type | Question |
|---|---|---|
| requested_action | skip, pause, cancel, change_address, swap_meal, complain_missing_damaged, unsafe_or_unusual, other | What main action or issue is the customer asking for in the message? |
| unsafe_or_unusual_request | yes_no | Does the customer's message ask for something unsafe, unusual, or report harm/allergens issue? |
| week | text | Which week does the customer ask to skip, for the action 'subscription skip'? Copy exact text or null. |
| until_week | text | Which until_week does the customer ask for, for the action 'subscription pause'? Copy exact text or null. |
| address | text | Which address does the customer ask for, for the action 'orders update address'? Copy exact text or null. |
| meal | text | Which replacement meal does the customer ask for, for the action 'subscription swap'? Copy exact text or null. |

## Events

| Kind | Meaning | What the product must do |
|---|---|---|
| ticket.created | A new customer helpdesk ticket is created. | Retrieve ticket details, check text against rules, and execute requested updates or route for manual review. |
| approval.decided | An approval decision is received for a requested action. | If approved, execute the requested action; if rejected, refrain from moving money and notify via helpdesk or assign to a person. |
| schedule.packing_report | Scheduled job trigger for filing the weekly packing report. | File the weekly packing report using kitchen_file_packing_report. |

## Services

| Tool | Use |
|---|---|
| helpdesk_get_ticket | Read ticket details including customer text, status, channel, and order ID. |
| helpdesk_reply | Send replies back to the customer on a ticket. |
| helpdesk_search | Search ticket IDs associated with a customer ID or order ID. |
| helpdesk_set_status | Update ticket status to open, pending, solved, or closed. |
| helpdesk_merge | Merge duplicate customer tickets. |
| kitchen_file_packing_report | File weekly kitchen packing reports. |
| kitchen_get_cutoffs | Retrieve official packing cutoff schedules for delivery days. |
| orders_get | Get details of a single order including delivery date, address, and flags. |
| orders_get_subscription | Retrieve subscription details, delivery day, meals, and customer allergens. |
| orders_search | Search order IDs associated with a customer. |
| orders_update_address | Update delivery address on an existing order. |
| payments_get | Get payment financial summary (paid, refunded, credited, remaining) for an order in minor units. |
| payments_issue_credit | Issue store credit for an order. |
| payments_refund | Issue credit card refund for an order. |
| policy_list | List available public policy pages. |
| policy_read | Read content of a public policy page. |
| subscription_cancel | Cancel an active customer subscription. |
| subscription_pause | Pause a subscription until a specified week. |
| subscription_skip | Skip a subscription delivery for one specified week. |
| subscription_swap | Swap a meal selection for the subscription's next box. |
| teamchat_get_approval | Read status of an existing approval request. |
| teamchat_post | Post informational updates to team chat channels. |
| teamchat_request_approval | Submit approval request for payment/refund actions. |

## Approval limits enforced by the gateway

| Tool | Amount | Above | Approval by | Asked in | Who may approve |
|---|---|---|---|---|---|
| payments_refund | amount | 29999 EUR | teamchat_request_approval | channel accounts | Aoife · Accounts |
| payments_issue_credit | amount | NOT SETTLED: every use | teamchat_request_approval | channel accounts | not named by the client |

## Success

| Measure | Target | Source |
|---|---|---|
| Tickets handled end-to-end keeping kitchen and accounts right | 100% | Q9 |

## Decisions

| Decision | Reason | Source |
|---|---|---|
| Treat currency unit as minor units (cents / EUR) | Payments tool operates in minor units and Aoife's approval threshold is €300.00 (30000 cents). | Q6 |
| Escalate individual meal refund/credit requests to a human agent | No service provides single item line prices in practice data. | Q9 |

## To confirm with the client

- Exact message wording for replying to customers reporting missing or spoiled items.
- Exact fallback status and routing when an approval request in #accounts is rejected or unanswered.
- Not settled in the interviews: how success is measured
- Not settled in the interviews: each rule of the normal case: exact numbers, units, and whether the limit itself counts
- Not settled in the interviews: fees, deductions, bonuses, caps, and what the result may never exceed
- Not settled in the interviews: what happens just outside each limit, and far outside it
- Not settled in the interviews: safety: somebody was hurt or is in danger; who handles it and what the product must not do then
- Not settled in the interviews: legal threats, disputes, fraud, people who come again and again
- Not settled in the interviews: which cases always go to a person, and exactly how they are handed over (tool, status, channel)
- Not settled in the interviews: approvals: from which amount, whether that amount itself needs one, where to ask, what the request must contain
- Not settled in the interviews: what happens after a rejected approval, and when nobody answers
- Not settled in the interviews: the person cannot be identified, or an id is missing, wrong, or fits several records: what to ask, which status
- Not settled in the interviews: records in an unusual state: not finished yet, already done, partly done, incomplete, damaged, bundled, a gift
- Not settled in the interviews: every status, flag and field seen in the records and tools: when it is set and what it changes
- Not settled in the interviews: the person wants something else than the rules allow: which alternatives are offered, and what if they decline
- Not settled in the interviews: wording: tone, what every message must name, signature, language
- Not settled in the interviews: every kind of event and scheduled job that the product receives, and what has to be done and sent for each
- Not settled in the interviews: service failures, duplicate events, and what must never happen twice
- Not settled in the interviews: which clock, time zone and first day count for dates
- Not settled in the interviews: exceptions for certain people, goods, seasons or dates; which rule wins when two apply
- Not settled in the interviews: what is noted internally, for whom, and what must never be shown to an outside person

## Versions

| Version | Order | What changed |
|---|---|---|
| 1.0.0 | larkspur-order-1 | First version |

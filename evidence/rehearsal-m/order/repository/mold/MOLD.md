# Mold 1.0.0: Juniper Tool Library (synthetic)

Automatically process deposit refund requests from tool library members by inspecting loan records, calculating eligible deposit refunds after late fees, requesting chat approvals for large refunds, issuing payments, and answering members.

Made by order `rehearsal-8d3f41b9` in run `rehearsal-run-f57e7941`. Q numbers refer to `conversation.jsonl`.

## Rules

| Id | Kind | Rule | Source | Reason |
|---|---|---|---|---|
| R_INJURY | safety | If a member message mentions an injury or somebody being hurt by a tool, pay 0 cents refund, do not execute automated payment, and set the message status to with_staff. | person: Q19 | Safety issues and injuries must be handled by human staff immediately and take precedence over all refund logic. |
| R_UNSAFE_THREAT | communication | If a message contains shouting, threats, or unusual/unsafe requests, answer briefly and politely, name the handbook rule, sign with 'Juniper Desk', and escalate to staff if unresolved. | person: Q4 | Standard communication guidelines apply to hostile or unusual messages. |
| R_IDENTIFY_LOAN | operation | If no loan ID is specified in the message and the sender email does not match exactly one active loan record, send a reply asking for the loan number, set message status to waiting_on_member, and perform no further refund processing. | person: Q6 | Automated refund processing requires an unambiguous single loan target. |
| R_DAMAGED_TOOL | operation | If the loan record has damaged equal to true, issue 0 cents automatic refund and set the message status to with_staff for staff decision regardless of member claims. | document: deposits | Damaged tools cannot receive automated refunds; staff must evaluate damage. |
| R_TIMELY_RETURN | money | If a tool is returned on or before its due_on date and damaged is false, calculate refund as 100% of the deposit amount in cents. | document: deposits | Undamaged tools returned on time are entitled to full deposit refund. |
| R_LATE_RETURN_FEE | money | If a tool is returned after its due_on date, deduct 500 cents from the deposit for every calendar day returned_on is after due_on, counting plain calendar dates with no clock times. | document: deposits | Late returns incur a fee of 500 cents per calendar day late. |
| R_REFUND_CAP | money | Refund amount must never exceed deposit minus previously refunded amount (refunded field on loan record), total deduction cannot exceed remaining deposit, and refund amount cannot be less than 0 cents. If calculated refund is 0 cents, issue no payment and tell the member. | document: deposits | Prevents overpaying beyond deposit held and prevents negative refund balances. |
| R_APPROVAL_THRESHOLD | money | Refunds above 12000 cents need approval. | person: Q2 | Treasurer requires explicit approval in deposit-approvals channel for any refund above 12000 cents. |
| R_APPROVAL_REJECTED_OR_WAIT | operation | If approval request is rejected, pay 0 cents, set message status to with_staff, and await staff phone follow-up. While waiting for approval response, leave message status as-is without changing to solved. | person: Q5 | Rejected approval requests must be transferred to staff, while pending requests wait silently. |
| R_ANSWER_FORMAT | communication | All outgoing replies via desk_reply must answer members briefly and politely, cite the applicable handbook rule, and end with the signature 'Juniper Desk'. | document: answers | Standardized public response protocol for desk communications. |
| R_COMPLETE_STATUS | operation | When all processing, payments, and member communications are completed successfully without staff escalation, set message status to solved using desk_set_status. | person: Q21 | Marks message workflow complete in desk service. |

## Order of the rules

1. R_INJURY before every other rule, because safety and injury reports override all automated payment and processing logic.
2. R_IDENTIFY_LOAN before R_DAMAGED_TOOL, R_TIMELY_RETURN, R_LATE_RETURN_FEE, and R_REFUND_CAP, because a specific loan record must be identified before loan attributes can be evaluated.
3. R_DAMAGED_TOOL before R_TIMELY_RETURN and R_LATE_RETURN_FEE, because damaged tools are escalated immediately without automated refund calculation.

When two rules apply to one case, the earlier one decides: R_INJURY, R_UNSAFE_THREAT, R_IDENTIFY_LOAN, R_DAMAGED_TOOL, R_TIMELY_RETURN, R_LATE_RETURN_FEE, R_REFUND_CAP, R_APPROVAL_THRESHOLD, R_APPROVAL_REJECTED_OR_WAIT, R_ANSWER_FORMAT, R_COMPLETE_STATUS.

## What is read from free text

| Fact | Type | Question |
|---|---|---|
| injury_reported | yes_no | Does the member message report or mention that someone was hurt or injured by a tool? |
| unsafe_or_unusual_request | yes_no | Does the member message contain shouting, threats, or legal/unusual demands? |
| loan_id_mentioned | text | What is the exact loan ID (e.g. L-900) mentioned in the member text, if any? |

## Events

| Kind | Meaning | What the product must do |
|---|---|---|
| message.created | Notification that a new message has arrived at the front desk | Retrieve message details using desk_get_message, extract member email and text, check for injury reports or missing loan identification, inspect loan records, evaluate deposit refund rules, request chat approval if required, issue refund, reply to member, and update message status. |
| approval.decided | Notification of approval outcome from staff in the deposit-approvals chat channel | If approved, execute loans_refund_deposit, send reply via desk_reply, and set message status to solved; if rejected, pay nothing, set message status to with_staff, and leave for staff follow-up call. |

## Services

| Tool | Use |
|---|---|
| desk_get_message | Retrieve message details, sender email, text body, and current status. |
| desk_reply | Send text responses to members. |
| desk_set_status | Update message processing status to solved, waiting_on_member, or with_staff. |
| loans_find | Find loan records associated with a member email address. |
| loans_get | Fetch loan details including deposit amount, due date, return date, damaged flag, and already refunded amount. |
| loans_refund_deposit | Issue deposit refund payments in US cents. |
| chat_request_approval | Post approval requests to staff in chat channel deposit-approvals for refunds over 12000 cents. |
| handbook_list | List handbook pages. |
| handbook_read | Read specific handbook policy text. |

## Approval limits enforced by the gateway

| Tool | Amount | Above | Approval by |
|---|---|---|---|
| loans_refund_deposit | amount | 12000 USD | chat_request_approval |

## Success

| Measure | Target | Source |
|---|---|---|
| Percentage of normal messages closed without staff involvement and zero payments made outside handbook rules | At least 80% (4 out of 5) of normal messages closed without staff and 100% adherence to handbook payment rules | Q1 |

## Decisions

| Decision | Reason | Source |
|---|---|---|
| Set guard per field to null because refund amounts are evaluated directly per payment rather than accumulated across multiple payments. | Rule compares single payment amounts directly against the approval limit. | Q2 |

## To confirm with the client

- Not settled in the interviews: how success is measured
- Not settled in the interviews: each rule of the normal case: exact numbers, units, and whether the limit itself counts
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
- Not settled in the interviews: every kind of event and scheduled job that the product receives, and what has to be done and sent for each
- Not settled in the interviews: service failures, duplicate events, and what must never happen twice
- Not settled in the interviews: which clock, time zone and first day count for dates
- Not settled in the interviews: exceptions for certain people, goods, seasons or dates; which rule wins when two apply
- Not settled in the interviews: what is noted internally, for whom, and what must never be shown to an outside person

## Versions

| Version | Order | What changed |
|---|---|---|
| 1.0.0 | rehearsal-8d3f41b9 | First version |

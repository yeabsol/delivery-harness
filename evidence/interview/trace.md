# One ticket from start to finish: TK-136 (Halden Run 2)

16 December 2026, EAT. Source: the harness's own stored records. Run 2 closed with a score of 65 (Run 1: 51).

**Result:** $77.00 refunded once, under rules R1, R5 and R6. It needed no approval, because the new limit is $150.

| Time | Step |
|---|---|
| 20:42:51 | The ticket arrives over Relay and is saved to disk. Relay has no signature on each message: trust comes from the private key on our outgoing connection. The request ID is the duplicate check. |
| 20:43:09 | `helpdesk_get_ticket` answers (attempt 1, version 1.0.0). |
| 20:43:12 | The model reads the customer's text. It only extracts facts; it never chooses an amount. |
| 20:43:42 | `payments_get_order` answers after 30 s. |
| 20:43:44 | The container is replaced with the corrected version. No money has moved for this ticket. |
| 20:44:15 | Attempt 2 starts from the saved ticket, now on version 1.1.0: `helpdesk_get_ticket` again. |
| 20:44:17 | The model reads the text again. |
| 20:44:29 | `payments_get_order`: line L1, $85.00 still refundable. |
| 20:44:33 | `helpdesk_customer_returns`: checked for R11 (more than 3 returns in 90 days). |
| 20:44:33 | Code, not the model, decides: $85.00 less the $8.00 return label = **$77.00**. |
| 20:44:38 | Sim Hours gets the answer `deferred`: accepted, work continues. |
| 20:44:43 | `payments_refund` succeeds, with idempotency key `…/payments_refund/interim/aa5f7794ccfa4239111f199d/money/L1`. The key is stored before the call, so a retry cannot pay twice. |
| 20:44:49 | `helpdesk_reply`: "Refund sent to the original payment method for $77.00. (R1, R5, R6) Halden Trail Support" |
| 20:44:53 | `helpdesk_set_status`: `solved`. |

## The change order

- It arrived at 20:41:43, in the middle of the run.
- Orders delivered from 15 November to 31 December now get 45 days. Late store credit gets 10% more, after the label fee. The approval limit falls from $250 to $150.
- Version 1.1.0 went live and `report_change_live` was confirmed at 20:43:40.
- TK-136 was decided after that, with the $150 limit in its record.

## What is still missing for Friday

- The harness does not yet build a product for a new client. For Halden, a model reads tickets inside a hand-written policy.
- A wrong assumption about one field sent most early tickets to a person. New data formats must be checked before the first customer arrives.
- Calls to the client's systems took 4 to 30 seconds, so there is little time left for retries.

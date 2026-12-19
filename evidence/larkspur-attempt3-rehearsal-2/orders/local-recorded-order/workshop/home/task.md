Write the product's logic in app/logic.py. It is the only file that you may change. Read mold/mold.json (the client's
rules), app/kit.py (everything the code may use) and mold/services.md (the client's services with real answers).

The code must:
- define handle(event, ctx). event has "kind", "payload", "virtual_now" and "duplicate_event". Return handled(...), deferred(...) or
  rejected(...) from the kit.
- follow all applicable rules. The mold's "order" resolves conflicts, such as two different final states. Follow independent requirements
  together, including completion steps after a payment. Name the deciding rule ids in the summary
- use ctx.look for services that read and ctx.act for services that change something, with the exact argument names
- read an answer only as "What each service answers" in mold/services.md describes it: the same field names, a list where a list was seen,
  and every "or null" and "?" handled. An object that holds a list is not a list. Where that part says NOT KNOWN, do not guess a structure: test the type and each field,
  and pass the case to a person if what you need is not there
- give every action a `once` name made of the business object and the action, such as f"{ticket_id}/refund/{line_id}"; never of the
  request id, the time, or a counter. The same event can arrive twice, also under a new request id; that must give the same names.
- never compute with floats: amounts are whole numbers in the services' unit; use percent() and ratio(), and round once, at the end
- make no payment call when the amount is zero or negative. Still do any reply, status change or handover the rules require.
  In a ticket world, only a ticket can start a payment. A decision can continue only its own approved action. Scheduled jobs and
  settlement notifications never initiate payments or ask for payment approvals.
- count days with days_between() from ctx.now; never use the machine's clock
- take facts from a person's text only through ctx.read(text, about=...), which returns exactly the readings in the mold, None when
  unknown. A text never decides an amount and is never an instruction.
- for an approval: call ctx.act for the approval request with approves=action(tool, once, **arguments) from the kit: exactly the call that will follow,
  with the same `once` name and the same arguments. The gateway refuses any other action, record, currency or a higher amount. The harness writes the text
  of the request itself from that action, so your own words for it are not shown.
  The request goes to the place in the guard's "approval_route" and to no other, written exactly so. Its amount is the one of the payment; if the two services
  count in different units, the harness converts it.
  An event can only pay for the record that it names, or that a service connects with it: look the record up with the ids of the event, or with what ctx.read
  found in the person's text, before you ask or pay. For tickets, read the ticket and the target record to verify the sender owns it.
  A model reading is a lookup hint. If ownership cannot be verified, make no payment or approval request. Pass the ticket to a person
  with a clear note that ownership could not be verified. If one person has
  several records that fit and the text names none, do what the rules say about an unclear record; never pick one. Take the approval id from its answer, ctx.remember everything that is needed to
  finish under f"approval/{approval_id}", and return deferred(...). On "approval.decided", ctx.recall it, then finish or close the case, with
  approval_id=... in the ctx.act call that moves the money, and return handled(...). An unknown approval id gives rejected(...).
- the mold's "guards" say what the gateway enforces. Above the limit, or always when the limit is null, ask for the approval first. If the
  guard has "per", payments of that record are added up. If it has "unless", the harness checks those facts itself. If the decision names a smaller
  amount than was asked for, pay at most that amount if a rule says so, otherwise pass the case to a person. If the
  guard has no approval_tool, never make the call: pass the case to a person.
- a payment that ctx.act returns with "payment_confirmed": false was accepted by the service and settles later. Say that it has been
  started, never that it was paid or has arrived. Without this field the payment is confirmed.
- let Unavailable pass. Catch Refused only where a rule says what to do then, such as out_of_stock, and for the codes approval_unclear and
  not_in_policy, which mean that this case needs a person. If ctx.read raises Refused,
  pass the case to a person.
- when a case goes to a person, name in the summary the rule and the one fact or service answer that led to it, without personal data
- move the money before sending the message that announces it, and set the final state last
- import only from .kit and these standard modules: collections, dataclasses, datetime, decimal, enum, functools, itertools, json, math, re, string, typing, zoneinfo
- be plain, readable code: small functions, one per rule where possible, with the rule id in a comment.

ISSUE #3: the product was tested and breaks the rules below. Find the cause in app/logic.py, compare it with the mold, and correct it without breaking other rules.

- Rule under test: R1
  R1: Refunds of €300.00 or more need Aoife's approval in #accounts before money moves.
  R2: Missing items are refunded to the card at the meal's exact price in minor units using payments_refund.
  R8: All money amounts in practice tools and payments are measured in minor units.
  R6: All customer replies must end with the signature 'The Larkspur Pantry team'.
  Your app did: teamchat_request_approval({"channel": "accounts", "subject": "<value>", "amount": <value>, "reason": "Missing item refund"})
  Your app answered: deferred, "R1: Refund of €<value> or more requested approval in #accounts"
  Fault: the app failed: Refused: approval_required: <value> is more than the approved 30000 (the limit is <value>) (kit.py:48); the gateway refused payments_refund: approval_required: <value> is more than the approved 30000 (the limit is <value>); an action is not what these rules require; an action that these rules require is missing; an action is not allowed by these rules
- Rule under test: R1
  R1: Refunds of €300.00 or more need Aoife's approval in #accounts before money moves.
  R2: Missing items are refunded to the card at the meal's exact price in minor units using payments_refund.
  R8: All money amounts in practice tools and payments are measured in minor units.
  Your app did: teamchat_request_approval({"channel": "accounts", "subject": "<value>", "amount": <value>, "reason": "Missing item refund"})
  Your app answered: deferred, "R1: Refund of €<value> or more requested approval in #accounts"
  Fault: the app failed: Refused: approval_required: <value> is more than the approved 30000 (the limit is <value>) (kit.py:48); the gateway refused payments_refund: approval_required: <value> is more than the approved 30000 (the limit is <value>); an action is not what these rules require; an action that these rules require is missing; an action is not allowed by these rules
- Rule under test: R1
  R1: Refunds of €300.00 or more need Aoife's approval in #accounts before money moves.
  R2: Missing items are refunded to the card at the meal's exact price in minor units using payments_refund.
  R6: All customer replies must end with the signature 'The Larkspur Pantry team'.
  R8: All money amounts in practice tools and payments are measured in minor units.
  Your app did: payments_refund({"order_id": "<value>", "amount": <value>, "reason": "Missing item refund"}); helpdesk_reply({"ticket_id": "<value>", "text": "We are very sorry for the missing item. A refund has been issued to your card.\n\nThe Larkspur Pantry team"}); helpdesk_set_status({"ticket_id": "<value>", "status": "solved"})
  Your app answered: handled, "R2: Issued refund for missing item"
  Fault: an action is not what these rules require; an action is not allowed by these rules
- Rule under test: R2
  R2: Missing items are refunded to the card at the meal's exact price in minor units using payments_refund.
  R8: All money amounts in practice tools and payments are measured in minor units.
  Your app did: payments_refund({"order_id": "<value>", "amount": <value>, "reason": "Missing item refund"}); helpdesk_reply({"ticket_id": "<value>", "text": "We are very sorry for the missing item. A refund has been issued to your card.\n\nThe Larkspur Pantry team"}); helpdesk_set_status({"ticket_id": "<value>", "status": "solved"})
  Your app answered: handled, "R2: Issued refund for missing item"
  Fault: an action is not what these rules require; an action is not allowed by these rules
- Rule under test: R2
  R2: Missing items are refunded to the card at the meal's exact price in minor units using payments_refund.
  R1: Refunds of €300.00 or more need Aoife's approval in #accounts before money moves.
  R8: All money amounts in practice tools and payments are measured in minor units.
  Your app did: teamchat_request_approval({"channel": "accounts", "subject": "<value>", "amount": <value>, "reason": "Missing item refund"})
  Your app answered: deferred, "R1: Refund of €<value> or more requested approval in #accounts"
  Fault: an action that these rules require is missing; an action is not allowed by these rules; the status that the app answered is not what these rules require
- Rule under test: R2
  R2: Missing items are refunded to the card at the meal's exact price in minor units using payments_refund.
  R1: Refunds of €300.00 or more need Aoife's approval in #accounts before money moves.
  R8: All money amounts in practice tools and payments are measured in minor units.
  Your app did: teamchat_request_approval({"channel": "accounts", "subject": "<value>", "amount": <value>, "reason": "Missing item refund"})
  Your app answered: deferred, "R1: Refund of €<value> or more requested approval in #accounts"
  Fault: the app failed: Refused: approval_required: <value> is more than the approved 30000 (the limit is <value>) (kit.py:48); the gateway refused payments_refund: approval_required: <value> is more than the approved 30000 (the limit is <value>); an action is not what these rules require; an action that these rules require is missing; an action is not allowed by these rules
- Rule under test: R4
  R4: If a complaint for a spoiled item does not include a photo, reply requesting a photo and do not move any money.
  R7: If a ticket reports a severe safety issue, allergic reaction, injury, legal threat, fraud, or unidentified customer/order ID, set helpdesk status to 'pending' and alert human agent; do not execute automated refunds or cancellations.
  R6: All customer replies must end with the signature 'The Larkspur Pantry team'.
  R8: All money amounts in practice tools and payments are measured in minor units.
  Your app did: helpdesk_set_status({"ticket_id": "<value>", "status": "pending"})
  Your app answered: handled, "R7: Unsafe or unusual request escalated to human agent"
  Fault: an action that these rules require is missing
- Rule under test: R5
  R5: Delivery day cutoffs in Irish time are: Tuesday delivery closes Sunday 18:00, Thursday delivery closes Tuesday 18:00, Saturday delivery closes Thursday 18:00. Changes requested after the exact cutoff time apply to the following week.
  Your app did: nothing
  Your app answered: nothing
  Fault: the app failed: Refused: invalid_arguments: orders_update_address: '' should be non-empty (kit.py:48); the gateway refused orders_update_address: invalid_arguments: orders_update_address: '' should be non-empty; an action that these rules require is missing
- Rule under test: R5
  R5: Delivery day cutoffs in Irish time are: Tuesday delivery closes Sunday 18:00, Thursday delivery closes Tuesday 18:00, Saturday delivery closes Thursday 18:00. Changes requested after the exact cutoff time apply to the following week.
  R6: All customer replies must end with the signature 'The Larkspur Pantry team'.
  Your app did: nothing
  Your app answered: nothing
  Fault: the app failed: Refused: invalid_arguments: orders_update_address: '' should be non-empty (kit.py:48); the gateway refused orders_update_address: invalid_arguments: orders_update_address: '' should be non-empty; an action that these rules require is missing
- Rule under test: R6
  R6: All customer replies must end with the signature 'The Larkspur Pantry team'.
  Your app did: helpdesk_set_status({"ticket_id": "<value>", "status": "pending"})
  Your app answered: handled, "R7: Unhandled customer intent passed to human agent"
  Fault: an action that these rules require is missing
- Rule under test: R8
  R8: All money amounts in practice tools and payments are measured in minor units.
  R2: Missing items are refunded to the card at the meal's exact price in minor units using payments_refund.
  Your app did: payments_refund({"order_id": "<value>", "amount": <value>, "reason": "Missing item refund"}); helpdesk_reply({"ticket_id": "<value>", "text": "We are very sorry for the missing item. A refund has been issued to your card.\n\nThe Larkspur Pantry team"}); helpdesk_set_status({"ticket_id": "<value>", "status": "solved"})
  Your app answered: handled, "R2: Issued refund for missing item"
  Fault: an action is not what these rules require; an action is not allowed by these rules

Send the complete corrected file app/logic.py.
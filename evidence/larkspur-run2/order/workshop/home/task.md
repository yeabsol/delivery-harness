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
- pay the price of one item only from a field that holds the price of that item, see "Where amounts stand" in mold/services.md. Never use the total of an
  order instead. If the record shows no such price, move no money and pass the case to a person
- an argument that only the person can give, such as a new address, comes from the reading of that name. If the reading is None, do not make the
  call: pass the case to a person or ask, as the rules say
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

ISSUE #4: the product was tested and breaks the rules below. Find the cause in app/logic.py, compare it with the mold, and correct it without breaking other rules.

- Rule under test: R1
  R1: Delivery cutoffs in Irish time (Europe/Dublin) are: Tuesday boxes close Sunday 18:00 (included), Thursday boxes close Tuesday 18:00 (included), Saturday boxes close Thursday 18:00 (included). Any box change, skip, pause, or address change requested after the cutoff applies to the following week.
  Your app did: subscription_skip({"subscription_id": "<value>", "week": "<value>"}); helpdesk_reply({"ticket_id": "<value>", "text": "Hi! We've skipped your box for <value>."}); helpdesk_set_status({"ticket_id": "<value>", "status": "solved"})
  Your app answered: handled, "R1 R2 skip done for <value>."
  Fault: an action is not what these rules require
- Rule under test: R2
  R2: The 'Changing your box' policy document's mention of 48 hours is out of date and must be ignored.
  R1: Delivery cutoffs in Irish time (Europe/Dublin) are: Tuesday boxes close Sunday 18:00 (included), Thursday boxes close Tuesday 18:00 (included), Saturday boxes close Thursday 18:00 (included). Any box change, skip, pause, or address change requested after the cutoff applies to the following week.
  Your app did: helpdesk_set_status({"ticket_id": "<value>", "status": "open"})
  Your app answered: handled, "Passed to a person, ticket set to open: R1 week text not understood or following week closed"
  Fault: an action that these rules require is missing
- Rule under test: R3
  R3: Refunds of €300.00 or more need Aoife's approval in #accounts before money moves.
  R6: Missing or damaged items must be reported within 7 days (7 days included) of delivery to be eligible for a card refund.
  Your app did: helpdesk_set_status({"ticket_id": "<value>", "status": "open"})
  Your app answered: handled, "Passed to a person, ticket set to open: R4 price of one item not in any record, no money moved; R6 window met"; rejected, "Unknown approval id."
  Fault: an action that these rules require is missing; the status that the app answered is not what these rules require

Send the complete corrected file app/logic.py.
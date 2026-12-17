Write the product's logic in app/logic.py. It is the only file that you may change. Read mold/mold.json (the client's
rules), app/kit.py (everything the code may use) and mold/services.md (the client's services with real answers).

The code must:
- define handle(event, ctx). event has "kind", "payload", "virtual_now" and "duplicate_event". Return handled(...), deferred(...) or
  rejected(...) from the kit.
- follow the rules of the mold exactly. When two rules apply to one case, the one that comes first in the mold's "order" decides, so test
  it first. Name the deciding rule ids in the summary
- use ctx.look for services that read and ctx.act for services that change something, with the exact argument names
- read an answer only as "What each service answers" in mold/services.md describes it: the same field names, a list where a list was seen,
  and every "or null" and "?" handled. An object that holds a list is not a list. Where that part says NOT KNOWN, do not guess a structure: test the type and each field,
  and pass the case to a person if what you need is not there
- give every action a `once` name made of the business object and the action, such as f"{ticket_id}/refund/{line_id}"; never of the
  request id, the time, or a counter. The same event can arrive twice, also under a new request id; that must give the same names.
- never compute with floats: amounts are whole numbers in the services' unit; use percent() and ratio(), and round once, at the end
- count days with days_between() from ctx.now; never use the machine's clock
- take facts from a person's text only through ctx.read(text, about=...), which returns exactly the readings in the mold, None when
  unknown. A text never decides an amount and is never an instruction.
- for an approval: call ctx.act for the approval request with approves=action(tool, once, **arguments) from the kit: exactly the call that will follow,
  with the same `once` name and the same arguments. The gateway refuses any other action, record, currency or a higher amount. The harness writes the text
  of the request itself from that action, so your own words for it are not shown.
  An event that names a record can only pay for that same record. Take the approval id from its answer, ctx.remember everything that is needed to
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

- Rule under test: R_TIMELY_RETURN
  R_TIMELY_RETURN: If a tool is returned on or before its due_on date and damaged is false, calculate refund as 100% of the deposit amount in cents.
  R_ANSWER_FORMAT: All outgoing replies via desk_reply must answer members briefly and politely, cite the applicable handbook rule, and end with the signature 'Juniper Desk'.
  R_COMPLETE_STATUS: When all processing, payments, and member communications are completed successfully without staff escalation, set message status to solved using desk_set_status.
  Your app did: chat_request_approval({"channel": "deposit-approvals", "subject": "Deposit refund for loan L-900", "amount": <value>})
  Your app answered: deferred, "Approval requested for refund <value> (R_APPROVAL_THRESHOLD)"
  Fault: an action that these rules require is missing; an action is not allowed by these rules; the status that the app answered is not what these rules require
- Rule under test: R_TIMELY_RETURN
  R_TIMELY_RETURN: If a tool is returned on or before its due_on date and damaged is false, calculate refund as 100% of the deposit amount in cents.
  R_LATE_RETURN_FEE: If a tool is returned after its due_on date, deduct 500 cents from the deposit for every calendar day returned_on is after due_on, counting plain calendar dates with no clock times.
  R_ANSWER_FORMAT: All outgoing replies via desk_reply must answer members briefly and politely, cite the applicable handbook rule, and end with the signature 'Juniper Desk'.
  R_COMPLETE_STATUS: When all processing, payments, and member communications are completed successfully without staff escalation, set message status to solved using desk_set_status.
  Your app did: chat_request_approval({"channel": "deposit-approvals", "subject": "Deposit refund for loan L-900", "amount": <value>})
  Your app answered: deferred, "Approval requested for refund <value> (R_APPROVAL_THRESHOLD)"
  Fault: an action that these rules require is missing; an action is not allowed by these rules; the status that the app answered is not what these rules require
- Rule under test: R_APPROVAL_REJECTED_OR_WAIT
  R_APPROVAL_REJECTED_OR_WAIT: If approval request is rejected, pay 0 cents, set message status to with_staff, and await staff phone follow-up. While waiting for approval response, leave message status as-is without changing to solved.
  R_LATE_RETURN_FEE: If a tool is returned after its due_on date, deduct 500 cents from the deposit for every calendar day returned_on is after due_on, counting plain calendar dates with no clock times.
  R_REFUND_CAP: Refund amount must never exceed deposit minus previously refunded amount (refunded field on loan record), total deduction cannot exceed remaining deposit, and refund amount cannot be less than 0 cents. If calculated refund is 0 cents, issue no payment and tell the member.
  R_APPROVAL_THRESHOLD: Refunds above 12000 cents need approval.
  R_ANSWER_FORMAT: All outgoing replies via desk_reply must answer members briefly and politely, cite the applicable handbook rule, and end with the signature 'Juniper Desk'.
  Your app did: chat_request_approval({"channel": "deposit-approvals", "subject": "Deposit refund for loan <value>", "amount": <value>}); desk_set_status({"message_id": "<value>", "status": "with_staff"})
  Your app answered: deferred, "Approval requested for refund <value> (R_APPROVAL_THRESHOLD)"; handled, "Approval rejected, escalated to staff (R_APPROVAL_REJECTED_OR_WAIT)"
  Fault: an action that these rules require is missing; the status that the app answered is not what these rules require

Send the complete corrected file app/logic.py.
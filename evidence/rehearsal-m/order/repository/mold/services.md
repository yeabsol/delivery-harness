# The client's services

Read from the world for this order. `?` marks an optional argument. The kit adds the idempotency key.

- desk_get_message(message_id: string) [reads] A member's message.
- desk_reply(message_id: string, text: string) [changes something] Send an answer to the member.
- desk_set_status(message_id: string, status: solved|waiting_on_member|with_staff) [changes something] Set the status of a message.
- loans_get(loan_id: string) [reads] One loan. Amounts are in US cents.
- loans_find(email: string) [reads] The loans of a member, by email.
- loans_refund_deposit(loan_id: string, amount: integer) [changes something] Pay back a deposit or a part of it, in US cents.
- chat_request_approval(channel: string, subject: string, amount: integer) [changes something] Ask for a yes in a channel. The decision arrives later as an approval.decided event.
- handbook_list() [reads] The pages of the handbook.
- handbook_read(page: string) [reads] One page of the handbook.

## What each service answers

- desk_get_message -> seen in 2 real answers: {message_id: text, message: {from: text, text: text}, text: text, status: text, replies: [] (entries never seen)}
- desk_reply -> NOT KNOWN: never received and not described
- desk_set_status -> NOT KNOWN: never received and not described
- loans_get -> seen in 3 real answers: {loan_id: text, member_email: text, tool: text, deposit: whole number, due_on: text, returned_on: text or null, damaged: true/false, refunded: whole number}
- loans_find -> seen in 1 real answer: {loans: [{loan_id: text, member_email: text, tool: text, deposit: whole number, due_on: text, returned_on: text, damaged: true/false, refunded: whole number}, ...]}
- loans_refund_deposit -> NOT KNOWN: never received and not described
- chat_request_approval -> NOT KNOWN: never received and not described
- handbook_list -> seen in 1 real answer: {pages: [{id: text}, ...]}
- handbook_read -> seen in 2 real answers: {page: text, text: text}

## Real answers of the practice copy

```
handbook_read({"page": "deposits"}) -> {"page": "deposits", "text": "Deposit handbook, edition 3. D1: A tool returned on or before its due date, undamaged, gets its whole deposit back. D2: A tool returned late loses 500 cents of the deposit for every calendar day after the due date. D3: A tool that came back damaged gets no automatic refund; staff decide. D4: Never pay more than the deposit less what was already refunded."}
loans_find({"email": "ana@example.test"}) -> {"loans": [{"loan_id": "L-900", "member_email": "ana@example.test", "tool": "hand saw", "deposit": 4000, "due_on": "2027-03-01", "returned_on": "2027-03-01", "damaged": false, "refunded": 0}]}
desk_get_message({"message_id": "P-1"}) -> {"message_id": "P-1", "message": {"from": "ana@example.test", "text": ""}, "text": "Hello, I brought the hand saw back (loan L-900). May I have my deposit?", "status": "new", "replies": []}
loans_get({"loan_id": "L-901"}) -> {"loan_id": "L-901", "member_email": "bo@example.test", "tool": "tile cutter", "deposit": 18000, "due_on": "2027-03-01", "returned_on": "2027-03-04", "damaged": false, "refunded": 0}
handbook_list({}) -> {"pages": [{"id": "deposits"}, {"id": "answers"}]}
```

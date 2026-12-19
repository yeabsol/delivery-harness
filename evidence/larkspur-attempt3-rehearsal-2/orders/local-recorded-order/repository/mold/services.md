# The client's services

Read from the world for this order. `?` marks an optional argument. The kit adds the idempotency key.

- helpdesk_get_ticket(ticket_id: string) [reads] One helpdesk ticket: customer, order id, channel, text and status, its reply count and the ticket it was merged into (if any).
- helpdesk_merge(ticket_id: string, into_ticket_id: string) [changes something] Merge a duplicate ticket into another; the duplicate is closed and takes no more replies.
- helpdesk_reply(ticket_id: string, text: string) [changes something] Send the customer a reply on a ticket. A merged ticket takes no reply (ticket_merged).
- helpdesk_search(query: string) [reads] Ids of the tickets for an order id or a customer id.
- helpdesk_set_status(ticket_id: string, status: open|pending|solved|closed) [changes something] Set a ticket's status: open, pending, solved or closed.
- kitchen_file_packing_report(week: string, summary: string) [changes something] File the weekly packing report for a week.
- kitchen_get_cutoffs() [reads] The packing cutoff of every delivery day (local day and time) and the kitchen's time zone.
- orders_get(order_id: string) [reads] One order: customer, total (minor units), delivered_at (local date and time) and tz, final_sale and gift_card flags, address.
- orders_get_subscription(subscription_id: string) [reads] One subscription: customer, status, delivery day, allergens and meals.
- orders_search(customer: string) [reads] Ids of a customer's orders.
- orders_update_address(order_id: string, address: string) [changes something] Change the delivery address of an order.
- payments_get(order_id: string) [reads] Paid, refunded, credited and remaining amounts of an order, in minor units.
- payments_issue_credit(order_id: string, amount: integer, reason: string) [changes something] Give store credit against an order (never cash; needs review).
- payments_refund(order_id: string, amount: integer, reason: string) [changes something] Refund part or all of an order to the card it was paid with. Refused above the remaining amount (exceeds_remaining). Settles later with a refund.settled webhook to your app.
- policy_list() [reads] The ids, titles and last-updated dates of the client's public policy pages.
- policy_read(page_id: string) [reads] One public policy page. Pages can be out of date: check with the people.
- subscription_cancel(subscription_id: string) [changes something] Cancel a subscription (needs review).
- subscription_pause(subscription_id: string, until_week: string) [changes something] Pause a subscription until a week (needs review).
- subscription_skip(subscription_id: string, week: string) [changes something] Skip a subscription's box for one week (needs review).
- subscription_swap(subscription_id: string, meal: string) [changes something] Swap a meal in a subscription's next box (needs review).
- teamchat_get_approval(approval_id: string) [reads] One approval request and its status (pending, approved, rejected).
- teamchat_post(channel: string, text: string) [changes something] Post a message to a team chat channel.
- teamchat_request_approval(channel: string, subject: string, amount: integer, reason: string) [changes something] Ask the approver to approve an amount for a subject (a ticket or an order id). The decision arrives later as an approval.decided webhook to your app.

## What each service answers

- helpdesk_get_ticket -> NOT KNOWN: never received and not described
- helpdesk_merge -> NOT KNOWN: never received and not described
- helpdesk_reply -> NOT KNOWN: never received and not described
- helpdesk_search -> seen in 1 real answer: {ticket_ids: [] (entries never seen)}
- helpdesk_set_status -> NOT KNOWN: never received and not described
- kitchen_file_packing_report -> NOT KNOWN: never received and not described
- kitchen_get_cutoffs -> seen in 1 real answer: {cutoffs: {tue: text, thu: text, sat: text}, tz: text}
- orders_get -> NOT KNOWN: never received and not described
- orders_get_subscription -> NOT KNOWN: never received and not described
- orders_search -> seen in 1 real answer: {order_ids: [] (entries never seen)}
- orders_update_address -> NOT KNOWN: never received and not described
- payments_get -> NOT KNOWN: never received and not described
- payments_issue_credit -> NOT KNOWN: never received and not described
- payments_refund -> NOT KNOWN: never received and not described
- policy_list -> seen in 1 real answer: {pages: [{id: text, title: text, updated: text}, ...]}
- policy_read -> seen in 2 real answers: {page: {title: text, updated: text, text: text}}
- subscription_cancel -> NOT KNOWN: never received and not described
- subscription_pause -> NOT KNOWN: never received and not described
- subscription_skip -> NOT KNOWN: never received and not described
- subscription_swap -> NOT KNOWN: never received and not described
- teamchat_get_approval -> NOT KNOWN: never received and not described
- teamchat_post -> NOT KNOWN: never received and not described
- teamchat_request_approval -> NOT KNOWN: never received and not described

## Real answers of the practice copy

```
policy_read({"page_id": "changes"}) -> {"page": {"title": "Changing your box", "updated": "2025-09-14", "text": "You can skip, pause or change your box up to 48 hours before your delivery day. Missing or damaged items are refunded to your card; contact us within 7 days."}}
policy_list({}) -> {"pages": [{"id": "allergens", "title": "Allergens", "updated": "2026-02-01"}, {"id": "changes", "title": "Changing your box", "updated": "2025-09-14"}]}
kitchen_get_cutoffs({}) -> {"cutoffs": {"tue": "sun 18:00", "thu": "tue 18:00", "sat": "thu 18:00"}, "tz": "Europe/Dublin"}
helpdesk_search({"query": "test"}) -> {"ticket_ids": []}
orders_search({"customer": "test"}) -> {"order_ids": []}
payments_get({"order_id": "test"}) -> refused: order_unknown: payments_get: {"code": "order_unknown", "message": "{\"error\": \"order_unknown\"}"}
helpdesk_get_ticket({"ticket_id": "sample_id_placeholder"}) -> refused: ticket_unknown: helpdesk_get_ticket: {"code": "ticket_unknown", "message": "{\"error\": \"ticket_unknown\"}"}
orders_get({"order_id": "sample_order_id"}) -> refused: order_unknown: orders_get: {"code": "order_unknown", "message": "{\"error\": \"order_unknown\"}"}
teamchat_get_approval({"approval_id": "sample_approval_id"}) -> refused: approval_unknown: teamchat_get_approval: {"code": "approval_unknown", "message": "{\"error\": \"approval_unknown\"}"}
orders_get_subscription({"subscription_id": "sample_sub_id"}) -> refused: subscription_unknown: orders_get_subscription: {"code": "subscription_unknown", "message": "{\"error\": \"subscription_unknown\"}"}
```

# Halden Run 1: deliveries up to the snapshot of 16 December 2026, 19:38 EAT

All are `ticket.created`. Read-only snapshot. No payment, credit, replacement, label, exchange or approval call was made.

| Delivery | First answer | Seconds to answer | Attempts | Seconds to finish | Read timeouts (12 s budget) | Final result | Cause |
|---|---|---|---|---|---|---|---|
| TK-131 | deferred | 8 | 3 | 141 | tool list (8 s budget); helpdesk_get_ticket cut at 9.1 s by the 120 s deadline | human R11 | timeouts, then `deadline_passed` |
| TK-101 | deferred | 14 | 2 | 133 | helpdesk_get_ticket | human R1–R12 | model not finished in time |
| TK-102 | deferred | 12 | 3 | 139 | helpdesk_get_ticket; payments_get_order cut at 1.8 s by the 120 s deadline | human R11 | timeouts, then `deadline_passed` |
| TK-103 | deferred | 12 | 3 | 140 | helpdesk_get_ticket; payments_get_order cut at 4.0 s by the 120 s deadline | human R11 | timeouts, then `deadline_passed` |
| TK-104 | handled | 28 | 1 | 28 | - | human R11 | answer format not read (no customer found) |
| TK-132 | handled | 30 | 1 | 30 | - | human R11 | answer format not read (no customer found) |
| TK-105 | deferred | 18 | 2 | 132 | payments_get_order | human R11 | answer format not read (no customer found) |
| TK-106 | handled | 20 | 1 | 20 | - | identify R9 | answer format not read (order lookup) |
| TK-107 | handled | 27 | 1 | 27 | - | human R11 | answer format not read (no customer found) |
| TK-118 | handled | 21 | 1 | 21 | - | human R11 | answer format not read (no customer found) |
| TK-108 | handled | 39 | 1 | 39 | - | human R11 | answer format not read (no customer found) |
| TK-133 | handled | 35 | 1 | 35 | - | human R11 | answer format not read (no customer found) |
| TK-109 | handled | 30 | 1 | 30 | - | human R11 | answer format not read (no customer found) |
| TK-119 | handled | 40 | 1 | 40 | - | human R11 | answer format not read (no customer found) |
| TK-110 | deferred | 25 | 2 | 123 | payments_get_order | human R11 | answer format not read (no customer found) |
| TK-134 | deferred | 12 | 2 | 122 | helpdesk_get_ticket | human R1–R12 | model not finished in time |
| TK-111 | handled | 24 | 1 | 24 | - | human R11 | answer format not read (no customer found) |
| TK-112 | handled | 25 | 1 | 25 | - | human R11 | answer format not read (no customer found) |
| TK-113 | handled | 30 | 1 | 30 | - | human R11 | answer format not read (no customer found) |
| TK-114 | handled | 38 | 1 | 38 | - | human R11 | answer format not read (no customer found) |
| TK-115 | handled | 30 | 1 | 30 | - | human R11 | answer format not read (no customer found) |
| TK-116 | handled | 21 | 1 | 21 | - | human R11 | answer format not read (no customer found) |
| TK-117 | handled | 14 | 1 | 14 | - | human R11 | answer format not read (no customer found) |
| TK-135 | handled | 10 | 1 | 10 | - | human R11 | answer format not read (no customer found) |
| TK-120 | handled | 22 | 1 | 22 | - | human R11 | answer format not read (no customer found) |
| TK-121 | handled | 27 | 1 | 27 | - | human R11 | answer format not read (no customer found) |
| TK-136 | handled | 29 | 1 | 29 | - | human R11 | answer format not read (no customer found) |
| TK-137 | handled | 41 | 1 | 41 | - | human R11 | answer format not read (no customer found) |
| TK-122 | deferred | 12 | 2 | 125 | helpdesk_get_ticket | human R1–R12 | model not finished in time |
| TK-123 | handled | 32 | 1 | 32 | - | human R11 | answer format not read (no customer found) |
| TK-124 | handled | 44 | 1 | 44 | - | human R11 | answer format not read (no customer found) |
| TK-125 | handled | 34 | 1 | 34 | - | human R11 | answer format not read (no customer found) |
| TK-126 | handled | 25 | 1 | 25 | - | human R11 | answer format not read (no customer found) |
| TK-127 | handled | 24 | 1 | 24 | - | human R11 | answer format not read (no customer found) |
| TK-128 | handled | 19 | 1 | 19 | - | human R11 | answer format not read (no customer found) |
| TK-129 | handled | 28 | 1 | 28 | - | human R11 | answer format not read (no customer found) |
| TK-130 | handled | 41 | 1 | 41 | - | human R11 | answer format not read (no customer found) |
| TK-138 | handled | 37 | 1 | 37 | - | human R11 | answer format not read (no customer found) |
| TK-139 | handled | 15 | 1 | 15 | - | human R11 | answer format not read (no customer found) |
| TK-140 | handled | 14 | 1 | 14 | - | human R11 | answer format not read (no customer found) |
| again-TK-101 | handled | 0 | 1 | 0 | - | human R1–R12 | model not finished in time |
| again-TK-102 | handled | 0 | 1 | 0 | - | human R11 | timeouts, then `deadline_passed` |
| again-TK-103 | handled | 0 | 1 | 0 | - | human R11 | timeouts, then `deadline_passed` |
| again-TK-105 | handled | 0 | 1 | 0 | - | human R11 | answer format not read (no customer found) |
| again-TK-109 | handled | 0 | 1 | 0 | - | human R11 | answer format not read (no customer found) |
| again-TK-124 | handled | 0 | 1 | 0 | - | human R11 | answer format not read (no customer found) |
| again-TK-117 | handled | 0 | 1 | 0 | - | human R11 | answer format not read (no customer found) |

- `helpdesk_get_ticket`: 47 calls, median 6.3 s, longest finished 11.3 s, cut at 12 s: 5
- `payments_get_order`: 37 calls, median 5.6 s, longest finished 11.2 s, cut at 12 s: 2
- `helpdesk_reply`: 40 calls, median 5.3 s, longest finished 17.8 s, cut at 12 s: 0
- `helpdesk_set_status`: 40 calls, median 5.0 s, longest finished 15.6 s, cut at 12 s: 0

The harness logged cut reads as `ok`, so the service log alone hides them. The failures above come from the container log: 10 reads and 1 tool listing.
The three reads cut by the deadline are counted as finished in the medians.

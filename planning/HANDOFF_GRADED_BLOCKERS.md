# The five blockers of a graded run

Friday 18 December 2026. Branch `graded-blockers`, made from `8d53235`. Codex gave `8d53235` PASS WITH NOTES for Rehearsal M and named these blockers. They reached us through the coordinator; no script for them has
arrived, so the tests follow the description. Status of all five: corrected and tested here, **not yet reviewed by Codex. The graded run stays blocked until Codex has reviewed this candidate.** Rehearsal M used `8d53235` unchanged: [its report](../evidence/rehearsal-m/README.md).

| # | Blocker | What the harness does now | Where |
|---|---|---|---|
| 1 | A service with the required field `target` refunded loan B at an event that names loan A | Every record and person of a payment must be named by the event, or be connected with it by an answer of the client's services or by the number in the person's text. This counts for any field name. A mismatch, an unconnected record, an unknown event, and one of several records of the same person that nothing singles out are held | `identity.py`, `consent.payment_records` |
| 2 | Another channel could authorise a payment | The guard has `approval_route` and `approvers`, taken from the client's own words. Another place, an unsettled required place, a decision that names another place, and a decision by somebody else are refused. If the client named an approver, a decision without `by` is refused too | `approvals.settle_routes`, `consent.shown`, `consent._decided_rightly` |
| 3 | A service in cents and one in dollars got the same 18000 | Both units are settled when the mold is made. The request carries the converted amount, and the decision is converted back. An unknown unit, another currency or an amount that does not fit exactly is held | `approvals.convert`, `consent.make_record` |
| 4 | `{"reset": true, "data": false}` and a bare `503` counted as a reset | The content of an envelope is judged by itself. A bare number counts only if it is 1 or 200 to 299 | `discovery.did_reset` |
| 5 | A reserved model request left after the operator's stop | The stop is asked for again when the client is ready, and once more right before the first byte is written on the open connection. A request that did not leave gives its place in the quota back | `models.watch_dispatch`, `routing._may_leave` |

## What Rehearsal M added

| Finding | Correction |
|---|---|
| A check about loan L-900 got the deposit of loan L-901. This closed the gate for a right product | Left-out fields come from the real answer about the same record; an unseen record keeps its own number (`checks.base_for`) |
| The examiner demanded a reply after a rejection because a rule says how replies look | After a rejection, a message is expected only if the rule about the rejection demands one. What was taken out stands in `not_demanded` |
| A first answer was expected as handled while an approval was open | It is deferred |
| 17 of 19 topics ended as "not settled" although they were answered | If the model only forgets the numbers, the questions that were asked about the topic count, unless the answer says nothing |

With these corrections the second and third version of the rehearsal's application pass 60 of 60 runs offline. This is a diagnostic replay, no release.

## Tests

[Results](../evidence/friday-preparation/graded_blockers_tests.txt). [Codex's earlier scripts](../evidence/friday-preparation/graded_blockers_codex_scripts.txt): 49 lines PASS. Three of them need the channel in the guard, which the new policy demands: [the helper](../evidence/friday-preparation/graded_blockers_routed.py) adds it and changes nothing else.

```
docker build --platform linux/amd64 --target test -t trp2-harness:candidate16 .
docker run --rm --network none trp2-harness:candidate16 python -m pytest -q -p no:cacheprovider tests/test_graded_blockers.py tests/test_rehearsal_m.py
docker run --rm --network none trp2-harness:candidate16 python scripts/plant_bugs.py blockers
```

## Known limits

- **More payments go to a person.** If a person has two orders and the message names none, the payment is held, also if the rules could choose between them.
- A text argument that the service does not require is read as a record only if its value was seen as one. A free text, a choice such as `refund_method`, or a status is never read as one.
- A channel is found in the client's words only if they say "channel" or "#". Otherwise the model has to name it, and it must stand in a confirmed rule or answer.
- An approver is recognised by name, id, role or the part of an address before the @. The platform signs the decision, so the harness does not check the rest of the address.
- Approvals that an older version asked for have no route in their record, so they are held after an upgrade.
- What a changing service answers never connects a record: the app chose its arguments, and a reply id says nothing about the case.
- The stop cannot call back a request whose first byte has left.
- A reply that an examiner wrongly demands is taken out only after a rejection. Elsewhere the examiner is told, but nothing enforces it.
- Rehearsal M never reached release, live deliveries or the change order. With real models they are NOT TESTED on this candidate.

## For Codex

Please try to pay for another record, person or amount: other field names, nested answers, lists, records under their own numbers, the app's own words in an answer, a second request for the same case, a decision from another place
or person, yen and dinar, and a stop at each moment of a model request. Please also check the other direction: honest payments that are now held.

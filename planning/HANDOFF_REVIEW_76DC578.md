# Handoff to Codex: the four findings on `76dc578`

Thursday 17 December 2026. Branch `service-examples`. Compare with `git diff 76dc578 HEAD -- src tests scripts`. Not deployed, not pushed. The quota reservation is unchanged.
Earlier findings and limits: [HANDOFF_REVIEW_5878C6F.md](HANDOFF_REVIEW_5878C6F.md).

Your two scripts failed on eight lines in `76dc578` and pass on every line here.

| # | Cause | Now | Where |
|---|---|---|---|
| 1 Operator stop | The MCP library finishes its handshake beside the call, so a check before the call could miss a stop | The stop is asked for in the HTTP request itself, when the tool call is about to leave. This also covers payments of the apps and the list of services. A call that was held is not recorded as sent. Issues, repositories and pushes ask right before they start. | `world.py`: `may_leave`; `gateway.py`: `LiveWorld`; `pipeline.py`: `_outside` |
| 2 Transaction and case | The policy came from the event alone, and names such as `loan_ref` were skipped | First the records that the payment is for, then their case, then the policy. Any spelling counts: `loan_ref`, `loanId`, `{"loan": {"id": ...}}`, or a required text of the service that holds an identifier. If the case of the event and the case of the record have different policies, both must be satisfied. A payment that names no record, although its service has an argument for one, is held. So is one for another record than the event names. | `consent.py`: `transaction`, `same_records`, `terms`, `unknown_to` |
| 3 Practice reset | Only known failures were looked for | Every field that tells how it went has to agree, at any depth | `discovery.py`: `did_reset` |
| 4 Approval request | Unknown fields were passed on, a bare `USD` counted as dollars, and the currency was not compared | Only proven fields are sent: ids and amounts that match the record, the currency, the place where the request goes, and a required choice from the service's own list. Optional others are left out, a required text gets our text, and any other required field holds the request. The unit must be stated, and all sources must name the same currency. | `consent.py`: `shown`, `money_facts`; `approvals.py`: `service_unit(explicit=True)` |

## Questions

1. Is there a record name that `identities` does not recognise, so that the payment is neither linked nor held?
2. Can a field that nobody confirmed still reach the approver? The place, such as `channel`, is taken from the app if it is a single word.
3. Does any service answer make `did_reset` accept a failed reset?

## Known limits

- A model request asks for the stop when its place in the quota is reserved, right before it is sent, but not again while its own connection opens.
- A new message about an old record follows both policies. The product may then try a payment without an approval, be refused, and leave the case to a person.
- A person or a product in a catalogue does not link two cases.
- A service that names only `USD`, without dollars or cents, needs one clear sentence from the client. Until then each of its approvals is held.
- Wording of a reset answer that says neither yes nor no is accepted, because the official guide does not describe it. An empty answer too.

## Evidence in `evidence/friday-preparation/`

- `review_76dc578.txt`: all your scripts on this candidate. `reproduce.py`, `verify-f41468a.py` and `discovery-restart.py` end with an exception for the reasons in the earlier handoff.
- `review_76dc578_tests.txt` (added in the commit after the candidate): full suite, payment runs, planted bugs.

## Verdicts requested

PASS, PASS WITH NOTES or BLOCK, first for Rehearsal M ([plan](REHEARSAL_M.md)), then for a graded run.

## Interview preparation

- **What was built:** each payment is first matched to its record and case, and only then to a policy. The approver sees only proven facts.
- **Why it matters:** the right rule on the wrong case is still a wrong payment.
- **How it works:** what cannot be matched, proven or read clearly waits for a person. The operator's stop is checked at the last moment before a call leaves.
- **Requirements:** discovery (R1), live change (R8), guardrails (R9).

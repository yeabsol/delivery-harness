# Larkspur preflight on 5606265

Read-only source review of `5606265ed9d6ecdee99e189a069c0c200f4b48ef`. Official requirements come from the saved Factory contract. Scenario details come from the attributed preview summary in `planning/SIMHOURS_LARKSPUR_STATUS.md:38`. The original preview and hosted behavior were not verified.

## Blockers

- **N3, payment ownership.** `src/harness/identity.py:203,247–249` allows a model reading to contribute an identifier as if the sender had written it. Verify ownership against the world's account or email before requesting approval or paying.
- **Refund settlement event identity.** The official settlement payload supplies `refund_id`. `src/harness/service.py:63–75,161–174` persists distinct webhook IDs independently and has no refund-specific event key. Verify that repeated settlement notifications with different webhook IDs do not repeat app effects. This is separate from N3.

## Notes

- **Discovery.** `src/harness/discovery.py:26,465–486,508–515` loads the roster and reserves questions against 60 per order. Verify evidence from Róisín, Declan, Aoife and Tomás.
- **Tools and tickets.** `src/harness/discovery.py:465–482` discovers schemas dynamically. Verify helpdesk, orders, subscription, payments, teamchat, policy, kitchen and practice reset. `src/harness/service.py:63–75` recognizes ticket replay identity. Verify top-level ticket text is read even when nested text is empty.
- **Packing report.** `src/harness/service.py:63–75` recognizes job and week. Filing exactly one report for the intended week at the Monday 09:00 trigger is not tested.
- **Approval webhook.** `src/harness/relay.py:313–328` forwards the envelope. `src/harness/consent.py:380–405` checks the approver and action binding. Hosted approval, rejection, duplicate and reordered delivery are not tested.
- **Change and clock.** `src/harness/pipeline.py:521–537` activates the healthy version before reporting it live and drains the previous version. `src/harness/apps.py:225–226` passes virtual time to the app. Verify continuity across the switch and policy cutoffs on the compressed clock.

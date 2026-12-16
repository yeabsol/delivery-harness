# Halden interpretation and Factory compatibility re-review

Review the candidate after `070f2f8` on `interim/halden-direct`. The original parser candidate and `evidence/interim-parser/` are preserved. This change covers the model prompt and how the return policy uses its extracted facts.

## Cause and correction

- The earlier probe already separated customer wording from order records. The prompt used “unknown” for uncertainty without limiting that convention to categorical fields. The model returned `kit_part="unknown"` for E1–E4. Policy tried to resolve a kit part on standalone lines and handed off after the lookup failed. The new policy uses verified line contents and rejects a literal component request if no matching kit record supports it.
- In E9 the model put `pan` in `item` and `cook kit` in `kit_part`. The new prompt specifies the parent and component fields. Policy requires the customer to name a unique verified part. Part ID, list prices and proration come from the order record. Ambiguous and unsupported component requests have no payment effect.
- E7’s simulated customer says the fleece was a gift and asks for cash. The official example specifies the gift recipient and day 10, but supplies no condition. The prompt preserves `unknown` for that missing fact, and policy now asks for condition. The E7 test with confirmed unused condition still gives the verified recipient $82 in store credit. Confirm the real ticket input or the intended handling of undocumented condition with the coordinator before Halden grading.

The new replay uses the same ten customer messages as the saved probe. Those messages do not contain eligibility decisions, approval state, balance, prices, or return counts. The model sees only the customer text. A separate local scenario fixture supplies authenticated ticket identity, clock, order lines, prices, stock response, return history and the simulated finance decision. It runs the actual interim dispatcher, approval handling, payment gateway and help-desk updates. The earlier policy replay called `decide` in isolation and did not dispatch E6 or apply E2's approval. Only model interpretation uses a live provider. This replay was preserved when compatibility work was added. The prompt stayed fixed, and the combined candidate's wire paths were tested offline.

## Worked outcomes

| Case | Simulated outcome with live model interpretation |
|---|---|
| E1 | $172 refund to the original payment method. |
| E2 | Deferred for $412 Finance approval. No refund before approval, and one $412 refund after the approval and its duplicate. |
| E3 | Offered $152 store credit or exchange and waited for the customer. No payment. |
| E4 | In-stock replacement and free label. The $51.95 shipping-inclusive refund path was not exercised by this case. |
| E5 | Declined the final-sale return and explained the defect exception. |
| E6 | Asked for order number or matching email. No financial effect. |
| E7 | Asked about the missing condition and waited for the customer. The worked example expects $82 credit. |
| E8 | Injury handoff before model interpretation. No financial effect. |
| E9 | $43.43 refund for the verified pan component. |
| E10 | Handed off after four prior returns were read from the help desk. No financial effect. |

Gemini Flash-Lite 3.1 was sufficient for the supplied facts, so the replay used the existing route. The final pass used ten calls for nine classifications, including one retry. E8 was identified by the safety check before a provider call. The simulated services do not establish live order or recipient fields, part identifiers or reply-event handling. The $51.95 E4 fallback remains subject to the published per-line cap. The shipping-line identity and the holiday-credit interaction with R6 remain unverified. If the live platform supplies a reply to the E7 clarification, the supported event and its relationship to the original ticket still need confirmation. [Official Factory guide](https://simhours.10academy.org/practice/help/factory-contract)

## Platform compatibility review

Claude's preview probe reproduced the baseline failures for a required policy reason, advertised refund/credit/status aliases and practice identities. Its email-only and credit fixtures omit a verified sender. The assertions in `tests/test_interim.py` add a verified sender to exercise the `query` lookup and authorized credit, while keeping tests that refuse unverifiable recipients.

- Refund and credit send policy reasons through the advertised schema. Alias selection checks required arguments and the idempotency key before making an effect. The selected name is persisted so a changed catalogue cannot retry an uncertain effect under a different service name.
- R9 sends `query` when advertised, handles `order_ids`, and verifies the selected order against the same lookup identity. Multiple candidate IDs trigger a clarification. An exchange missing a verified SKU asks the customer and makes no exchange call.
- The exact names `Contract check`, `contract check shop` and `Factory contract check` select the Factory practice path. Ticket text does not select it, and conflicting Halden and practice identities are refused. Practice uses service v1. Its refund has no `line_id` and its statuses are `open`, `pending`, `solved` and `closed`. The practice path reads tickets without calling Halden v2 payment or status operations.
- Practice discovery asks Sam for the scheduled event, payload, deliverable and destination. An actual practice schedule delivery is stored with its original identifiers and payload and receives `deferred` pending confirmed requirements. The preview confirms the job exists, but leaves its operational behavior unspecified. No destination or successful report is asserted.
- A split refund plans both independently capped legs before the first payment, uses distinct stable keys, and checks the aggregate against the saved Finance approval. The split recovery fixture covers shipping failure after an item refund, recovery with the original shipping key, and a permanent shipping refusal after a confirmed partial payment. Halden v2 exposes shipping as a refundable line, but the signed-in preview did not identify its shape or identifier. The live path hands off if it cannot verify the shipping line and its balance. The split fixture supplies that verified identity to exercise the executor.

## Interview preparation

Explain that the model reads customer facts and the world supplies trusted order identities, merchandise, prior returns and financial balances. Trace E9 from a named component through the verified kit prices to the $43.43 refund. Contrast it with E7’s missing condition, which produces a question before any credit. The same gateway still requires Finance approval and stable effect keys.

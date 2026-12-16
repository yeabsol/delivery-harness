# Halden interim targeted re-review

Review the commit on `interim/halden-direct` immediately after `707c287`. The coordinator approved three corrections. Practice-only authorization remains in force and Halden remains unauthorized.

| Finding | Expected behavior | Review evidence |
|---|---|---|
| Replacement wording | Use the structured model result. Conflicting acceptance and refusal prompt a choice. | `tests/test_interim.py` covers all eight acceptance phrasings in `r3.py`, the six previously reported refusal phrasings, and two model conflicts. |
| R9 order identification | A valid number or a matching lookup email identifies the order. Verify the email against the full order. Refunds use the original payment method, and store credit still needs a verified recipient. | Tests cover missing and alternate ticket email with a valid number, matching sender and customer-provided email, invalid number with email fallback, a mismatched lookup result, missing identification, and an email that identifies an order but cannot authorize credit. |
| E4 covered defect | Default to replacement with a free label unless the customer declines or their preferences conflict. Preserve stock and refund checks. | Tests cover the cracked headlamp with no stated preference, in-stock replacement with a zero-fee label, unavailable stock with a within-cap refund, an above-cap shipping-inclusive fallback handed to a person, and repeated delivery. |

The logs under `evidence/interim-targeted/` include the unmodified Claude `r3.py` before and after. Its synthetic probe prints observations. The pytest cases assert the expected behavior, including the previously verified approval, policy-version, recovery and keyed-effect regressions. The $51.95 shipping-inclusive fallback remains subject to the published per-line cap. Its live mechanism remains unresolved.

## Interview preparation

Explain how the model reports replacement preference without deciding policy, how R9 identifies an order separately from authorization to issue store credit, and how E4 defaults to replacement while the stock and financial controls remain in code.

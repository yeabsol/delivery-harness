# Design

The harness turns a client's request into a running app and then serves that app's traffic. Its main idea: **the model that writes the app never decides whether the app is good enough.**

## From order to release

1. **Front door.** Sim Hours calls four tools over Relay or signed HTTPS. An order is stored and acknowledged within seconds; the work continues in the background and survives a restart.
2. **Discovery.** The harness reads the client's documents, looks at practice records and interviews the client's people, at most 60 questions. Every question and answer is stored.
3. **Mold.** A model writes the specification: rules, approval limits, events and the order in which rules win. Each rule names the answer or document it comes from. A rule nobody stated is marked "default" with a reason. Code checks limits and sources against the client's own words.
4. **Builder.** It writes one file, `app/logic.py`, in a folder without Git access, keys or any way to the checks. The commits go to a separate repository for each product, under the harness's own GitHub account.
5. **Examiner.** A different model writes checks from the mold and real service records, without seeing the app. Code refuses checks that are impossible, contradict another check or invent records.
6. **Gate.** The app is released only if every check passes and every rule has a check, including yes and no to each approval. The builder learns which rule failed and what its app did, not the expected answer. After two corrections without success, the order ends without a release.
7. **Release and change.** A new version starts beside the old one, is checked, and then takes over. Every delivery records the version that served it.

## Safety at run time

An app cannot reach the client's services itself. Every call goes through the gateway, which:

- refuses a payment above the limit without its own approval, and any payment its event does not lead to;
- gives every change a fixed key, so a repeated event does nothing twice;
- sends approval requests only where the client said;
- treats customer text as data. It is turned into fixed facts and can never set an amount.

If something is unclear, the case goes to a person. We accept lower scores for that: a case handed over can be fixed, a wrong payment often cannot.

## Decisions and their price

| Decision | Why | Price |
|---|---|---|
| A strict gate with no override | Wrong money moves are worse than no app | Both Larkspur apps were refused, so those runs served no traffic |
| Builder and examiner are different models | One model repeats its own misunderstanding | More calls, and the examiner's mistakes also block a release |
| The examiner corrects its own checks; code only refuses them | A review found that repairing a check in code could change what it tests | More retries |
| Free models first, paid ones for building and checking | The free models failed or ran out on Larkspur run 1 | 0.64 USD for run 2 |
| SQLite in one volume | Simple, and restarts are safe | One machine, one harness |

## What we learned on Larkspur

- **Run 1:** 56 questions brought only 8 different answers. The interview now asks everybody directly about refunds, credits and wording, and goes on to topics a person was not asked about.
- **Run 2:** our own note "item price not seen" became a client rule that blocked refunds. Such notes are now removed by code.
- **Run 2:** a corrected check moved from below the approval limit to the limit itself. That is now refused.
- **Run 3:** it was started on the old container, whose memory held a failed order with the same id, so the harness ignored it. An order should be known by its id **and** run id. This is not fixed in the code; a new data volume avoids it.

These changes are in commit `c890adf` and passed the whole test suite, but have not met real models in a run yet.

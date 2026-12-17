# Interim: answers to the open questions

Thursday 17 December 2026. Sources: `evidence/halden-run2/run2_records.json`, `evidence/halden-run3/run3_records.json` and the code at commit `09bfd1f`. Times are UTC. The ticket texts were not saved, so some causes are inferred and marked so. The Run 3 database was read again, without changes, after Docker recovered.

## TK-117: handed to a person with rule R11

- **Recorded, Run 3:** the harness read the ticket, waited 2.7 s, then handed off. It never looked up the order.
- **Confirmed in the Run 3 database:** the light model was called for TK-117 and answered (2.7 s). The fixed pattern check runs before that call, so it did not fire. The only R11 exit between the model and the order lookup is `facts.risk != "none"`. So the light model marked the message as risky. (TK-108 has no model call: there the fixed pattern check fired.)
- **Recorded, Run 2:** the same ticket id passed this step and reached the order and the returns history. It then ran out of time. So one model answer differed between two runs, if the message was the same.
- **Not known:** which risk the model named, and what the right outcome was. The score page says only that R11 was wrong.
- **Lesson for the build:** one unconfirmed model answer must not end a case. Save the reason for every handoff.

## TK-109: handed to a person with "R1–R12"

- **Recorded, Run 3:** ticket, order HO-109 and returns history were all read. The decision step then refused to decide. "R1–R12" is its answer when a fact is missing or unclear.
- **Run 2 is a different case:** the order-line defect (fixed in `bdb2bc2`) and then the deadline.
- **Candidate causes, none confirmed:** the returned line could not be identified; or the order is a kit. For a kit, the code hands off whenever the customer does not say whether pieces are missing. That is too strict for a whole-kit return.
- **Why it is not confirmed:** the code discards the error text, and neither the message nor the order was saved.

## Discovery: 14 of 17

- The score page gives only the numbers 4, 9 and 17. We do not know which topics they are. They are not our rule numbers.
- 42 questions were asked. Four got no answer: return window (Ivy), injuries (Rosa), time of the label fee (Tomas), error 503 (Sam).
- About 14 answers were vague. Final sale and the refund cap were asked once each, and the answers were about something else. No follow-up was asked, because the questions were a fixed list.
- **Lesson for the build:** ask again, or ask another person, when an answer does not cover the question. Otherwise record a marked default.

## What the change really was

- **No code was built during the change.** The new rules were already written in the interim before Run 3.
- The harness compared the change order with a fixed pattern, recorded version 1.1.0 and switched the rules on for tickets opened from the change time: a 45-day holiday window, the 10% late credit and a $150 approval limit. Earlier tickets kept the old rules.
- It reported the change live 40 seconds after the order arrived (21:26:01 to 21:26:41 EAT).
- The six interview questions about the change returned only the old rules. The change came from the order text.
- Say this openly in the submission. It is not a generated app, a separate examiner or a side-by-side deployment.

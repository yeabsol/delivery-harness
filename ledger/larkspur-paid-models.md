# Paid model costs, Larkspur run 2

Two limits hold at the same time:

- **Harness cap: 3 USD in total** for run 2 (coordinator, 19 December 2026, 19:00 EAT; it was 2 USD before), and never more than the key has left. Set to **2.99** for run 2, because the test calls used a fraction of a cent.
- **Key limit: 3 USD a week**, set by the program, reset on Monday 03:00 Addis time (stated by the coordinator).

Every paid call is entered here, test calls included. **Spent so far: 0.00015 USD** (two test calls).

| When (EAT) | What | Model | Tokens in / out | Cost in USD | Evidence |
|---|---|---|---|---|---|
| 19 Dec 2026, 18:10 | Price list read, no model call | - | - | 0.00 | OpenRouter's public model list |
| 19 Dec 2026, 18:02 | Key limit read (0 USD, nothing used), no model call | - | - | 0.00 | OpenRouter's key page |
| 19 Dec 2026, 19:02 | Key limit read again: limit 0, used 0, left 0, no credit. Not the program's key. Highest allowed cap 0. Test calls not made. | - | - | 0.00 | `scripts/key_budget.py` |
| 19 Dec 2026, 19:28 | New key read: limit 3 a week, used 0, left 3, reset 21 Dec 00:00 UTC (Monday 03:00 Addis time). No model call | - | - | 0.00 | `scripts/key_budget.py`, image of `36f35f6` |
| 19 Dec 2026, 19:28 | Test call, builder: ok, 1,052 ms | `anthropic/claude-sonnet-5.5` | 23 / 9 | 0.000136 | `scripts/try_paid_pair.py`, cost as stated by OpenRouter |
| 19 Dec 2026, 19:28 | Test call, examiner: ok, 963 ms | `openai/gpt-5.6-luna` | 16 / 9 | 0.000014 | `scripts/try_paid_pair.py`, cost as stated by OpenRouter |

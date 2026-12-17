# Independent review evidence for Claude Code

The reviewed baseline is `880612e9f9d384ef7566769ce57e40200190f6f6` on `friday-preparation`. `reproduce.py` collects the independent probes used in that review. It uses synthetic data, temporary SQLite files and stand-in services. It requires no credentials, protected scenario material, model calls or deployment.

Run the script from the repository root in PowerShell. Use a Linux test-stage image built from an archive of the exact candidate under review. The baseline image is already available locally as `trp2-harness:review-880612e`.

```powershell
$env:PYTHONUTF8 = '1'
Get-Content -LiteralPath evidence/independent-review-880612e/reproduce.py -Raw -Encoding UTF8 |
    docker run --rm -i --network none -e PYTHONPATH=/app/src:/app/tests trp2-harness:review-880612e python -
```

Each comparison prints `PASS` or `DEFECT`, followed by the observed and expected result. A zero exit code only means the probes executed. The verified output is in [baseline-880612e.txt](baseline-880612e.txt). The `Synthetic effects` line shows which payments were actually forwarded to the stand-in. An early-settlement probe checks the stored outcome, the returned outcome and the number of sends separately. The examiner probe uses the real offline `Bench` and an app that requests approval only on the second delivery.

## Invariants for the next candidate

| Requirement | What to verify | Material impact |
|---|---|---|
| R9 approval scope, case and amount | An approval applies only to its verified action and case, up to the amount the person approved. A conditional exemption applies only when the case meets it. | Safety and outcome correctness |
| R9 currency and units | The tool, policy and approval agree on currency and units. If evidence conflicts or is incomplete, the affected payment stays held. | Safety and outcome correctness |
| R8 and R9 policy version and scope | Open cases keep the applicable policy when a change requires it. Split legs count together when the policy sets a case-wide threshold. | Safety, correctness and change handling |
| R7 and C9 settlement identity and recovery | A completion belongs to the same transaction, order and currency where supplied. Settlement before the reply and repeated deliveries converge on the same confirmed result under the original key. | Safety, correctness and availability |
| R5 examiner event ordering | `R9-1` requests approval on the first delivery and adds no effects on the second. A valid event-dependent transition passes, and a wrong final state fails. | Correctness, grading confidence and availability |
| R2 discovery evidence | Explicit service errors stay unanswered. Usable policy statements remain available for citation. | Correctness and availability |

The per-case amount applies when policy makes the case the unit of approval. The held path for unresolved payment evidence is an acceptable limitation when it preserves the original key, prevents unapproved effects and leaves the outcome visible for follow-up. Operator conveniences and other optional work do not substitute for these invariants.

Issue separate verdicts for a synthetic rehearsal intended as release evidence and for a graded run. Isolated diagnostic probes can run while defects are open. A graded verdict also needs evidence for the intended live deployment. Sandbox compatibility is excluded under the tutor clarification.

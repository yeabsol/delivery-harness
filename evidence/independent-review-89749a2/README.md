# Independent review evidence for 89749a2

Run from the repository root in PowerShell against the Linux test image built from commit `89749a2826fa540fd49109e4caee1b516a4dfcdc`.

```powershell
Get-Content -LiteralPath evidence/independent-review-89749a2/reproduce.py -Raw |
    docker run --rm -i --network none -e PYTHONPATH=/app/src:/app/tests trp2-harness:review-89749a2 python -
```

The probe uses synthetic service responses and temporary SQLite files. Each comparison prints the observed and expected results. See [baseline-89749a2.txt](baseline-89749a2.txt) for the output. On a later candidate, use its own test-stage image. Exit zero means the script ran. Read each `DEFECT` line independently.

The original [880612e reproducer](../independent-review-880612e/reproduce.py) also ran against 89749a2 and all its comparisons passed. Keep both scripts when testing the next correction. The newer script adds a misleading approval message, conflicting case and loan IDs, changed identifiers with spaces, first payment after a policy switch on a case with no earlier action, contradictory refund amounts, and approval timing when later evidence triggers the request.

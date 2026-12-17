# Independent review of 5878c6f

These probes run offline in the test-stage image built from the frozen candidate. They use synthetic fixtures and disposable SQLite files. The paid-call probe uses a local stand-in provider and cannot incur cost.

Run from this directory in PowerShell.

```powershell
Get-Content -LiteralPath reproduce.py -Raw |
    docker run --rm -i --network none -e PYTHONPATH=/app/src:/app/tests trp2-harness:review-5878c6f python -
Get-Content -LiteralPath discovery-restart.py -Raw |
    docker run --rm -i --network none -e PYTHONPATH=/app/src:/app/tests trp2-harness:review-5878c6f python -
```

The reproduced results are in baseline.txt and discovery-restart.txt. The previous repositories' independent-review-880612e and independent-review-89749a2 scripts passed all comparisons.

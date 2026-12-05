# ScopeProof

A local, deterministic change-control demo for an EPC contractor. Reconcile a synthetic approved BOQ, field work records, change-order revisions and approvals. Quantify corroborated work beyond approved coverage and extract a reproducible evidence pack. Disputed or missing records are sent to review instead of being monetized.

```sh
python -m scopeproof report --inputs examples --as-of 2026-11-30 --html out/review.html --json out/report.json
python -m scopeproof evidence --inputs examples --as-of 2026-11-30 --project P0000 --item I0000000 --json out/pack.json
python -m scopeproof verify --inputs examples --pack out/pack.json
python -m unittest discover -v
```

Open the generated standalone HTML in a modern browser. Python 3.11+, no Python runtime dependencies. The reproducible [single-machine run](../benchmarks/local.json) covers 24,000 synthetic positions and 256,000 rows. The report is checked against a closed-form oracle and a complete replay. No customer data, no legal claims, and no production connector. Hashes prove consistency with the source files supplied to the verifier, not authorship or admissibility.

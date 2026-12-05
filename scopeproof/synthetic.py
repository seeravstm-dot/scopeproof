"""Deterministic generator; fixture outcomes use separate closed-form arithmetic."""
from contextlib import ExitStack
import csv
from pathlib import Path
from .core import SCHEMAS

AS_OF = "2026-11-30"

def generate(out, items):
    if not 1 <= items <= 250_000:
        raise ValueError("items must be 1..250000")
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    if any((out / (n + ".csv")).exists() for n in SCHEMAS):
        raise ValueError("refusing to replace source CSVs; choose a fresh directory")
    with ExitStack() as stack:
        writers = {n: csv.writer(stack.enter_context((out / (n + ".csv")).open(
            "x", encoding="utf-8", newline=""))) for n in SCHEMAS}
        for n, writer in writers.items():
            writer.writerow(SCHEMAS[n])
        for i in range(items):
            p, item, order = f"P{i // 1000:04d}", f"I{i:07d}", f"CO{i:07d}"
            writers["baseline"].writerow((p, item, "m2", 10_000, 75_000))
            details = [(p, f"{item}-{j}", item, "2026-11-10", 2500, f"ACT-{i}-{j}") for j in range(4)]
            details.append((p, f"{item}-EXTRA", item, "2026-11-12", 4000,
                            "" if i % 6 == 4 else f"ACT-{i}-EXTRA"))
            for row in details:
                writers["work"].writerow(row)
            writers["work"].writerow(details[0])
            if i % 6 == 5:
                disputed = list(details[0])
                disputed[4] = 9000
                writers["work"].writerow(disputed)
            writers["revisions"].writerow((p, order, 1, item, 2000, "2026-11-01"))
            writers["revisions"].writerow((p, order, 2, item, 4000, "2026-11-05"))
            writers["approvals"].writerow((p, order, 1, 1, "2026-11-02",
                                          "approved" if i % 6 != 0 else "rejected"))
            if i % 6 in {2, 3, 5}:
                approved = "2026-12-03" if i % 6 == 3 else "2026-11-07"
                writers["approvals"].writerow((p, order, 2, 1, approved, "approved"))

def oracle(items):
    n0, n1, n2, n3, n4, n5 = ((items + 5 - k) // 6 for k in range(6))
    return {"items": items, "covered": n2, "uncovered": n0+n1+n3, "review": n4+n5,
            "uncovered_value_minor": n0*300_000 + (n1+n3)*150_000}

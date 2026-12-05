"""Deterministic evidence-backed scope reconciliation."""
from __future__ import annotations
import csv
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
import hashlib
import io
import json
from pathlib import Path
import re

SCHEMAS = {
    "baseline": ("project", "item", "unit", "qty_milli", "rate_minor"),
    "work": ("project", "work_id", "item", "performed_on", "qty_milli", "evidence_ref"),
    "revisions": ("project", "order_id", "revision", "item", "qty_milli", "submitted_on"),
    "approvals": ("project", "order_id", "revision", "decision_seq", "decided_on", "decision"),
}
KEYS = {
    "baseline": ("project", "item"), "work": ("project", "work_id"),
    "revisions": ("project", "order_id", "revision"),
    "approvals": ("project", "order_id", "revision", "decision_seq"),
}
ID = re.compile(r"[A-Za-z0-9._:-]{1,120}\Z")
NUM_FIELDS = {"qty_milli", "rate_minor", "revision", "decision_seq"}
DAY_FIELDS = {"performed_on", "submitted_on", "decided_on"}

def stable_json(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True, allow_nan=False)

def sha(data):
    return hashlib.sha256(data).hexdigest()

def normalize_date(value):
    if date.fromisoformat(value).isoformat() != value:
        raise ValueError("date must be YYYY-MM-DD")
    return value

def parse(raw):
    result = {}
    for field, value in raw.items():
        if not isinstance(value, str):
            raise ValueError("invalid CSV field")
        value = value.strip()
        if field in NUM_FIELDS:
            if not value.isascii() or not value.isdecimal() or len(value) > 12:
                raise ValueError(f"nonnegative integer required: {field}")
            value = int(value)
            if field != "qty_milli" and value == 0:
                raise ValueError(f"positive integer required: {field}")
            if field == "qty_milli" and "work_id" in raw and value == 0:
                raise ValueError("executed quantity must be positive")
        elif field in DAY_FIELDS:
            value = normalize_date(value)
        elif field == "decision":
            if value not in {"approved", "rejected", "revoked"}:
                raise ValueError("invalid approval decision")
        elif field != "evidence_ref" or value:
            if not ID.fullmatch(value):
                raise ValueError(f"invalid identifier: {field}")
        result[field] = value
    return result

@dataclass(frozen=True)
class Record:
    dataset: str
    line: int
    data: dict
    digest: str

    def reference(self):
        return {"dataset": self.dataset, "ending_line": self.line,
                "canonical_sha256": self.digest, "row": self.data}

@dataclass
class Dataset:
    name: str
    digest: str
    raw_count: int
    duplicate_count: int
    clean: dict
    disputed: dict
    repeated: dict

def load_one(directory, name):
    content = (Path(directory) / (name + ".csv")).read_bytes()
    stream = io.StringIO(content.decode("utf-8-sig"), newline="")
    reader = csv.reader(stream, strict=True)
    try:
        if tuple(next(reader)) != SCHEMAS[name]:
            raise ValueError(f"{name}: exact header required")
    except StopIteration as exc:
        raise ValueError(f"{name}: empty CSV") from exc
    distinct = defaultdict(dict)
    repeated = defaultdict(list)
    raw_count = duplicates = 0
    for values in reader:
        raw_count += 1
        try:
            if len(values) != len(SCHEMAS[name]):
                raise ValueError("column count mismatch")
            data = parse(dict(zip(SCHEMAS[name], values)))
        except ValueError as exc:
            raise ValueError(f"{name}:{reader.line_num}: {exc}") from exc
        key = tuple(data[field] for field in KEYS[name])
        fingerprint = sha(stable_json(data).encode("utf-8"))
        record = Record(name, reader.line_num, data, fingerprint)
        if fingerprint in distinct[key]:
            repeated[key].append(record)
            duplicates += 1
        else:
            distinct[key][fingerprint] = record
    clean, disputed = {}, {}
    for key, rows in distinct.items():
        pool = list(rows.values())
        if len(pool) == 1:
            clean[key] = pool[0]
        else:
            disputed[key] = pool
    return Dataset(name, sha(content), raw_count, duplicates, clean, disputed, dict(repeated))

class Scope:
    def __init__(self, inputs, as_of):
        self.as_of = normalize_date(as_of)
        self.datasets = {name: load_one(inputs, name) for name in SCHEMAS}
        self.groups = defaultdict(list)
        self.flags = defaultdict(set)
        self.work = Counter()
        self.authorized = Counter()
        self.global_flags = Counter()
        self.calculate()

    def put(self, key, row, disposition):
        self.groups[key].append((row, disposition))

    def flag(self, key, reason):
        self.flags[key].add(reason)

    def calculate(self):
        baseline, work, revisions, approvals = (self.datasets[k] for k in SCHEMAS)
        for key, row in baseline.clean.items():
            self.put(key, row, "baseline")
        for key, records in baseline.disputed.items():
            self.flag(key, "conflicting_baseline")
            for row in records:
                self.put(key, row, "conflicting_baseline")
        for key, records in work.disputed.items():
            for row in records:
                if row.data["performed_on"] <= self.as_of:
                    itemkey = (row.data["project"], row.data["item"])
                    self.flag(itemkey, "conflicting_work")
                    self.put(itemkey, row, "conflicting_work")
        for row in work.clean.values():
            d = row.data
            key = (d["project"], d["item"])
            if d["performed_on"] > self.as_of:
                continue
            if not d["evidence_ref"]:
                self.flag(key, "missing_work_evidence")
                self.put(key, row, "missing_work_evidence")
                continue
            self.work[key] += d["qty_milli"]
            self.put(key, row, "counted_work")

        revision_keys_by_order = defaultdict(set)
        for revision in (revisions.clean, revisions.disputed):
            for key in revision:
                revision_keys_by_order[key[:2]].add(key)
        decisions = defaultdict(list)
        blocked = set()
        for key, records in approvals.disputed.items():
            if any(row.data["decided_on"] <= self.as_of for row in records):
                blocked.add(key[:3])
                decisions[key[:3]].extend((row, "conflicting_approval") for row in records
                                          if row.data["decided_on"] <= self.as_of)
        for key, row in approvals.clean.items():
            if row.data["decided_on"] <= self.as_of:
                decisions[key[:3]].append((row, "approval_log"))
        for key in decisions.keys() - (revisions.clean.keys() | revisions.disputed.keys()):
            self.global_flags["orphan_approval_revision"] += 1

        for revision_keys in revision_keys_by_order.values():
            selected = None
            scope_items = set()
            for key in sorted(revision_keys):
                if key in revisions.disputed:
                    for row in revisions.disputed[key]:
                        if row.data["submitted_on"] <= self.as_of:
                            itemkey = key[0], row.data["item"]
                            scope_items.add(itemkey)
                            self.flag(itemkey, "conflicting_revision")
                            self.put(itemkey, row, "conflicting_revision")
                            for decision, disposition in decisions[key]:
                                self.put(itemkey, decision, disposition)
                    continue
                row = revisions.clean[key]
                if row.data["submitted_on"] > self.as_of:
                    if decisions[key]:
                        self.global_flags["approval_before_submission"] += 1
                    continue
                itemkey = key[0], row.data["item"]
                scope_items.add(itemkey)
                for decision, disposition in decisions[key]:
                    self.put(itemkey, decision, disposition)
                if key in blocked:
                    self.flag(itemkey, "conflicting_approval")
                    self.put(itemkey, row, "blocked_revision")
                    continue
                trail = sorted((x[0] for x in decisions[key]), key=lambda x: x.data["decision_seq"])
                days = [x.data["decided_on"] for x in trail]
                if any(day < row.data["submitted_on"] for day in days) or days != sorted(days):
                    self.flag(itemkey, "invalid_approval_timeline")
                    self.put(itemkey, row, "blocked_revision")
                    continue
                if not trail or trail[-1].data["decision"] != "approved":
                    self.put(itemkey, row, "not_approved")
                    continue
                if selected is not None:
                    old, old_item = selected
                    self.put(old_item, old, "superseded_approved")
                selected = row, itemkey
            if len(scope_items) > 1:
                for itemkey in scope_items:
                    self.flag(itemkey, "order_item_changed")
                if selected:
                    self.put(selected[1], selected[0], "blocked_revision")
            elif selected:
                row, itemkey = selected
                self.authorized[itemkey] += row.data["qty_milli"]
                self.put(itemkey, row, "effective_approved")
        for key in self.groups.keys() - baseline.clean.keys():
            if key not in baseline.disputed:
                self.flag(key, "missing_baseline")

    def result(self, key):
        baseline = self.datasets["baseline"].clean.get(key)
        flags = sorted(self.flags.get(key, ()))
        sources = self.groups[key]
        if not sources:
            raise KeyError(key)
        work = self.work[key]
        authorized = self.authorized[key]
        base = baseline.data["qty_milli"] if baseline else None
        rate = baseline.data["rate_minor"] if baseline else None
        # Incomplete or contradictory evidence can understate approval or execution.
        # Carry the clearly supported quantities but do not monetize a disputed item.
        valid = rate is not None and not flags
        uncovered = max(0, work - base - authorized) if valid else None
        minor = (uncovered * rate + 500) // 1000 if valid else None
        return {"project": key[0], "item": key[1],
                "unit": baseline.data["unit"] if baseline else None,
                "baseline_qty_milli": base, "evidenced_work_qty_milli": work,
                "approved_extra_qty_milli": authorized, "estimate_rate_minor": rate,
                "uncovered_qty_milli": uncovered, "uncovered_value_minor": minor,
                "status": ("review" if not valid else "uncovered" if uncovered else "covered"),
                "flags": flags, "evidence_rows": len(sources)}

    def manifest(self):
        return {k: {"name": k + ".csv", "sha256": d.digest, "raw_rows": d.raw_count,
                    "exact_duplicate_rows": d.duplicate_count,
                    "conflicting_keys": len(d.disputed)} for k, d in self.datasets.items()}

    def report(self):
        rows = [self.result(k) for k in sorted(self.groups)]
        summary = Counter(r["status"] for r in rows)
        return {"schema": "scopeproof/report-v1", "as_of": self.as_of, "currency": "RUB",
                "summary": {"items": len(rows),
                            **{k: summary[k] for k in ("covered", "uncovered", "review")},
                            "uncovered_value_minor": sum(r["uncovered_value_minor"] or 0 for r in rows)},
                "global_flags": dict(sorted(self.global_flags.items())),
                "manifest": self.manifest(), "items": rows}

    def evidence(self, project, item):
        key = project, item
        if key not in self.groups:
            raise KeyError(key)
        result = self.result(key)
        evidence = sorted(self.groups[key], key=lambda x: (x[0].dataset, x[0].line, x[1]))
        rows = []
        for row, disposition in evidence:
            dataset = self.datasets[row.dataset]
            key = tuple(row.data[field] for field in KEYS[row.dataset])
            copies = dataset.repeated.get(key, ())
            rows.append({**row.reference(), "disposition": disposition,
                         "exact_copy_ending_lines": [x.line for x in copies if x.digest == row.digest]})
        return {"schema": "scopeproof/evidence-v1", "as_of": self.as_of, "currency": "RUB",
                "manifest": self.manifest(), "item": result, "evidence": rows}

def verify_evidence(pack, directory):
    """Match source archives/rows; never claims authenticity or legal admissibility."""
    if not isinstance(pack, dict) or pack.get("schema") != "scopeproof/evidence-v1":
        return ["unsupported evidence schema"]
    problems = []
    manifest = pack.get("manifest")
    if not isinstance(manifest, dict):
        return ["invalid manifest"]
    for name in SCHEMAS:
        expected = manifest.get(name)
        try:
            data = (Path(directory) / (name + ".csv")).read_bytes()
            if not isinstance(expected, dict) or sha(data) != expected.get("sha256"):
                problems.append(f"source hash mismatch: {name}")
        except OSError:
            problems.append(f"source missing: {name}")
    if problems:
        return problems
    try:
        item = pack["item"]
        computed = Scope(directory, pack["as_of"]).evidence(item["project"], item["item"])
    except (ValueError, KeyError, TypeError):
        return ["cannot regenerate pack"]
    if stable_json(computed) != stable_json(pack):
        problems.append("pack contents differ from reconstructed result")
    return problems

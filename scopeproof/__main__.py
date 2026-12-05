"""ScopeProof CLI, Python 3.11+, standard library only."""
import argparse
import csv
import io
import json
import os
from pathlib import Path
import tempfile
from time import perf_counter
from .core import SCHEMAS, Scope, verify_evidence
from .panel import render
from .synthetic import AS_OF, generate, oracle

def write(path, value, protect=None):
    path = Path(path)
    if protect and path.resolve() in {(Path(protect)/(n+".csv")).resolve() for n in SCHEMAS}:
        raise ValueError("refusing to overwrite source CSV")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix="scopeproof-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as target:
            target.write(value)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)

def to_json(data):
    return json.dumps(data, ensure_ascii=False, indent=2)+"\n"

def bench(path, items):
    start=perf_counter()
    generate(path,items)
    generated=perf_counter()
    scope=Scope(path,AS_OF)
    report=scope.report()
    reconciled=perf_counter()
    expected=oracle(items)
    if report["summary"] != expected:
        raise RuntimeError(f"oracle mismatch: {expected} != {report['summary']}")
    if report["manifest"]["work"]["exact_duplicate_rows"] != items:
        raise RuntimeError("duplicate handling failed")
    replay=Scope(path,AS_OF).report()
    checked=perf_counter()
    if replay != report:
        raise RuntimeError("replay determinism failed")
    return {"synthetic":True,"input_rows":sum(x["raw_rows"] for x in report["manifest"].values()),
            "exact_work_duplicates":items,"actual":report["summary"],"expected":expected,
            "files_bytes":sum(x.stat().st_size for x in Path(path).glob("*.csv")),
            "seconds":{"generate":round(generated-start,3),
                       "reconcile":round(reconciled-generated,3),
                       "replay_and_compare":round(checked-reconciled,3)},
            "verified":["independent closed-form oracle","identical report on complete replay"]}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    cmd=parser.add_subparsers(dest="cmd",required=True)
    for name in ("generate","benchmark"):
        p=cmd.add_parser(name)
        p.add_argument("--inputs",required=True,type=Path)
        p.add_argument("--items",type=int,default=60 if name=="generate" else 24000)
    for name in ("report","evidence"):
        p=cmd.add_parser(name)
        p.add_argument("--inputs",required=True,type=Path)
        p.add_argument("--as-of",required=True)
        p.add_argument("--json",type=Path)
        if name=="report":
            p.add_argument("--html",type=Path)
            p.add_argument("--csv",type=Path)
        else:
            p.add_argument("--project",required=True)
            p.add_argument("--item",required=True)
    p=cmd.add_parser("verify")
    p.add_argument("--inputs",required=True,type=Path)
    p.add_argument("--pack",required=True,type=Path)
    a=parser.parse_args()
    try:
        if a.cmd=="generate":
            generate(a.inputs,a.items)
            result={"synthetic":True,"items":a.items,"as_of":AS_OF}
        elif a.cmd=="benchmark":
            result=bench(a.inputs,a.items)
        elif a.cmd=="verify":
            problems=verify_evidence(json.loads(a.pack.read_text(encoding="utf-8")),a.inputs)
            print(to_json({"valid":not problems,"problems":problems}),end="")
            return 0 if not problems else 1
        else:
            scope=Scope(a.inputs,a.as_of)
            if a.cmd=="evidence":
                full=scope.evidence(a.project,a.item)
                result=full
            else:
                full=scope.report()
                result=full["summary"] if a.json or a.html or a.csv else full
                paths=[p.resolve() for p in (a.html,a.csv,a.json) if p]
                if len(set(paths))!=len(paths):
                    raise ValueError("output paths must be distinct")
                if a.html:
                    write(a.html,render(full),a.inputs)
                if a.csv:
                    stream=io.StringIO(newline="")
                    items=full["items"]
                    if items:
                        writer=csv.DictWriter(stream,fieldnames=list(items[0]))
                        writer.writeheader()
                        writer.writerows({**entry,"flags":";".join(entry["flags"])} for entry in items)
                    write(a.csv,stream.getvalue(),a.inputs)
            if a.json:
                write(a.json,to_json(full),a.inputs)
        print(to_json(result),end="")
        return 0
    except (OSError, ValueError, KeyError, TypeError, csv.Error) as exc:
        parser.exit(2,f"scopeproof: {exc}\n")

if __name__=="__main__":
    raise SystemExit(main())

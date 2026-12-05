import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from scopeproof.core import SCHEMAS, Scope, verify_evidence
from scopeproof.synthetic import AS_OF, generate, oracle

class CoreTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
    def row(self,name,data):
        with (self.root/(name+".csv")).open("a",newline="",encoding="utf-8") as f:
            csv.writer(f).writerow(data)
    def minimal(self):
        for dataset, columns in SCHEMAS.items():
            self.row(dataset,columns)
        self.row("baseline",("P","I","m2",1000,1200))
        self.row("work",("P","ACT","I","2026-11-01",2000,"E1"))
    def test_oracle_many_sizes(self):
        for count in (1,5,6,7,25):
            target=self.root/str(count)
            generate(target,count)
            scope=Scope(target,AS_OF)
            self.assertEqual(oracle(count),scope.report()["summary"])
            self.assertEqual(count,scope.datasets["work"].duplicate_count)
    def test_duplicate_evidence_locator(self):
        self.minimal()
        self.row("work",("P","ACT","I","2026-11-01",2000,"E1"))
        scope=Scope(self.root,AS_OF)
        pack=scope.evidence("P","I")
        self.assertEqual(pack["item"]["uncovered_value_minor"],1200)
        record=next(x for x in pack["evidence"] if x["dataset"]=="work")
        self.assertEqual(record["ending_line"],2)
        self.assertEqual(record["exact_copy_ending_lines"],[3])
    def test_field_conflict_excluded_from_valuation(self):
        self.minimal()
        self.row("work",("P","ACT","I","2026-11-01",2100,"E1"))
        result=Scope(self.root,AS_OF).result(("P","I"))
        self.assertIn("conflicting_work",result["flags"])
        self.assertIsNone(result["uncovered_value_minor"])
    def test_missing_evidence_excluded(self):
        self.minimal()
        self.row("work",("P","ACT2","I","2026-11-01",20000,""))
        result=Scope(self.root,AS_OF).result(("P","I"))
        self.assertEqual(result["evidenced_work_qty_milli"],2000)
        self.assertEqual(result["status"],"review")
    def test_revision_and_cutoff(self):
        self.minimal()
        self.row("revisions",("P","CO",1,"I",250,"2026-11-03"))
        self.row("revisions",("P","CO",2,"I",1000,"2026-11-06"))
        self.row("approvals",("P","CO",1,1,"2026-11-03","approved"))
        self.row("approvals",("P","CO",2,1,"2026-11-07","approved"))
        old=Scope(self.root,"2026-11-06").result(("P","I"))
        self.assertEqual(old["uncovered_qty_milli"],750)
        new=Scope(self.root,"2026-11-08").result(("P","I"))
        self.assertEqual(new["approved_extra_qty_milli"],1000)
        self.assertEqual(new["uncovered_value_minor"],0)
    def test_revocation_falls_back_to_other_approved_revision(self):
        self.minimal()
        for rev,qty in ((1,250),(2,1000)):
            self.row("revisions",("P","CO",rev,"I",qty,"2026-11-02"))
            self.row("approvals",("P","CO",rev,1,"2026-11-03","approved"))
        self.row("approvals",("P","CO",2,2,"2026-11-05","revoked"))
        result=Scope(self.root,AS_OF).result(("P","I"))
        self.assertEqual(250,result["approved_extra_qty_milli"])
    def test_approval_timeline_and_conflict(self):
        self.minimal()
        self.row("revisions",("P","CO",1,"I",1000,"2026-11-05"))
        self.row("approvals",("P","CO",1,1,"2026-11-04","approved"))
        result=Scope(self.root,AS_OF).result(("P","I"))
        self.assertIn("invalid_approval_timeline",result["flags"])
        self.row("approvals",("P","CO",1,1,"2026-11-04","rejected"))
        result=Scope(self.root,AS_OF).result(("P","I"))
        self.assertIn("conflicting_approval",result["flags"])
    def test_orphan_approval_is_reported(self):
        self.minimal()
        self.row("approvals",("P","NO-ORDER",1,1,"2026-11-04","approved"))
        result=Scope(self.root,AS_OF).report()
        self.assertEqual({"orphan_approval_revision":1},result["global_flags"])
    def test_missing_baseline_no_valuation(self):
        self.minimal()
        self.row("work",("P","ACT2","MISSING","2026-11-01",2000,"E2"))
        row=Scope(self.root,AS_OF).result(("P","MISSING"))
        self.assertEqual(row["flags"],["missing_baseline"])
        self.assertIsNone(row["uncovered_qty_milli"])
    def test_changed_item_in_same_order_goes_to_review(self):
        self.minimal()
        for rev,item in ((1,"I"),(2,"I2")):
            self.row("revisions",("P","CO",rev,item,1000,"2026-11-01"))
            self.row("approvals",("P","CO",rev,1,"2026-11-05","approved"))
        scope=Scope(self.root,AS_OF)
        for item in ("I","I2"):
            row=scope.result(("P",item))
            self.assertIn("order_item_changed",row["flags"])
            self.assertEqual(0,row["approved_extra_qty_milli"])
    def test_evidence_tampering_and_source_bytes(self):
        self.minimal()
        pack=Scope(self.root,AS_OF).evidence("P","I")
        self.assertEqual([],verify_evidence(pack,self.root))
        altered=json.loads(json.dumps(pack))
        altered["item"]["uncovered_value_minor"]=999_999
        self.assertIn("pack contents differ",verify_evidence(altered,self.root)[0])
        self.row("work",("P","ACT2","I","2026-11-01",2000,"E2"))
        self.assertIn("source hash mismatch: work",verify_evidence(pack,self.root))
    def test_malformed_record_refused(self):
        self.minimal()
        self.row("work",("P","ACT2","I","2026-11-39",2000,"E2"))
        with self.assertRaisesRegex(ValueError,r"work:3:"):
            Scope(self.root,AS_OF)
    def test_cli_downloadable_outputs(self):
        def run(*args):
            return subprocess.run([sys.executable,"-m","scopeproof",*map(str,args)],text=True,
                                  capture_output=True,check=False)
        self.minimal()
        data=self.root/"report.json"
        html=self.root/"review.html"
        csvfile=self.root/"table.csv"
        result=run("report","--inputs",self.root,"--as-of",AS_OF,
                   "--json",data,"--html",html,"--csv",csvfile)
        self.assertEqual(0,result.returncode,result.stderr)
        self.assertEqual(1,json.loads(data.read_text(encoding="utf-8"))["summary"]["uncovered"])
        self.assertIn("SCOPEPROOF",html.read_text(encoding="utf-8"))
        self.assertIn("uncovered_value_minor",csvfile.read_text(encoding="utf-8"))
        pack=self.root/"pack.json"
        result=run("evidence","--inputs",self.root,"--as-of",AS_OF,"--project","P","--item","I","--json",pack)
        self.assertEqual(0,result.returncode,result.stderr)
        self.assertEqual(0,run("verify","--inputs",self.root,"--pack",pack).returncode)
        pack.write_text(pack.read_text(encoding="utf-8").replace('"currency": "RUB"','"currency": "USD"'),encoding="utf-8")
        self.assertEqual(1,run("verify","--inputs",self.root,"--pack",pack).returncode)
        result=run("report","--inputs",self.root,"--as-of",AS_OF,"--json",self.root/"work.csv")
        self.assertEqual(2,result.returncode,result.stderr)

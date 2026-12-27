"""Synthetic verification and validation tasks sharing registered sources."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from uvyazka.cli import main
from uvyazka.core import Workspace
from uvyazka.decision_readiness import decision_readiness, summary_text
from uvyazka.ingest import scan
from uvyazka.project_structure import ProjectStructure
from uvyazka.review_work import ReviewWork


class DecisionReadinessTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.sources = root / "input"
        self.sources.mkdir()
        self.source = self.sources / "equipment.csv"
        self.source.write_text("Pump,10\n", encoding="utf-8")
        self.ws = Workspace(root / "state")
        self.ws.create_project("p", "Synthetic", self.sources)
        scan(self.ws, "p")
        structure = ProjectStructure(self.ws, "p")
        structure.build()
        table = structure.catalog("tables")["items"][0]
        self.anchor = {k: table["source"][k] for k in ("doc_id", "sha256")}
        self.work = ReviewWork(self.ws, "p")

    def create(self, task, count=1):
        units = [dict(id=str(i), title=f"Condition {i}", sources=[self.anchor]) for i in range(count)]
        self.work.create(task, task, "One source", units, "create-" + task)

    def pair(self, outcome="match"):
        for task, result in (("schema", "match"), ("reserve", outcome)):
            self.create(task)
            self.work.conclude(task, "0", result, "Synthetic check", 1, "finish-" + task)

    def read(self):
        return decision_readiness(self.ws, "p", ["schema"], ["reserve"])

    def test_selected_matches_never_approve_and_changed_bytes_invalidate_both(self):
        self.pair()
        self.create("unselected")
        report = self.read()
        self.assertEqual(report["status"], "ready_for_consideration")
        self.assertFalse(report["accepted"])
        self.assertFalse(report["complete_project_review"])
        self.assertEqual(report["groups"]["validation"]["tasks"][0]["revision"], 2)
        self.source.write_text("Pump,11\n", encoding="utf-8")
        stale = self.read()
        self.assertEqual(stale["status"], "needs_attention")
        for group in stale["groups"].values():
            task = group["tasks"][0]
            self.assertEqual(task["outcomes"]["match"], 0)
            self.assertEqual(task["issues"][0]["reason"], "needs_recheck")
            self.assertIn("source_changed", task["issues"][0]["stale_reasons"])

    def test_complete_work_with_findings_and_missing_group(self):
        self.pair("discrepancy")
        report = self.read()
        self.assertEqual(report["status"], "needs_attention")
        self.assertIn("Разобрать расхождение", summary_text(report))
        task = report["groups"]["validation"]["tasks"][0]
        self.assertEqual(task["counts"]["reviewed"], 1)
        self.assertEqual(task["issues"][0]["unit_id"], "0")
        missing = decision_readiness(self.ws, "p", ["schema"], [])
        self.assertEqual(missing["groups"]["validation"]["status"], "missing")
        self.assertEqual(missing["status"], "needs_attention")
        self.assertIn("Валидация — выберите задачи", summary_text(missing))
        self.assertEqual(decision_readiness(self.ws, "p", [], [])["status"], "needs_attention")

    def test_all_units_multiple_tasks_and_cli(self):
        self.pair("question")
        self.create("more", 105)
        self.work.update("more", [dict(unit_id="0", state="working"),
                                  dict(unit_id="104", state="blocked", notes="Need specification")],
                         1, "update", "New evidence")
        args = ["--home", str(self.ws.home), "decision-readiness", "p", "--verification", "schema",
                "--verification", "more", "--validation", "reserve"]
        with redirect_stdout(io.StringIO()) as output:
            main([*args, "--json"])
        group = json.loads(output.getvalue())["groups"]["verification"]
        self.assertEqual((group["unresolved"], group["total"]), (105, 106))
        issues = group["tasks"][1]["issues"]
        self.assertEqual([issues[i]["reason"] for i in (0, 1, -1)], ["working", "pending", "blocked"])
        with redirect_stdout(io.StringIO()) as output:
            main(args)
        self.assertIn("Уточнить открытый вопрос", output.getvalue())
        self.assertIn("104 · Condition 104", output.getvalue())

    def test_same_check_cannot_cover_both_roles_and_changed_analysis_is_stale(self):
        self.pair()
        original = self.work.get("schema")["units"][0]["result"]
        self.work.update("reserve", [dict(unit_id="0", result=original)], 2, "reuse", "Same check")
        reused = self.read()
        self.assertEqual(reused["status"], "needs_attention")
        self.assertEqual(reused["groups"]["validation"]["tasks"][0]["issues"][0]["reason"], "reused_check")
        self.work.analyses.save(
            original["analysis_id"], None, "Revised", "Changed assessment",
            {"checks": [dict(id="result", title="Revised", status="match")]}, original["reader"],
            "revision", expected_revision=1, reason="Reread evidence",
            related_sources=[dict(self.anchor, reason="Source")],
        )
        report = self.read()
        self.assertEqual(report["status"], "needs_attention")
        for group in report["groups"].values():
            issue = group["tasks"][0]["issues"][0]
            self.assertIn("analysis_revision_changed", issue["stale_reasons"])

    def test_no_double_counting_or_cross_project_lookup(self):
        self.create("schema")
        self.ws.create_project("other", "Other", self.sources)
        for first, second in [(["schema"], ["schema"]), (["schema", "schema"], []),
                              ("schema", []), ([str(i) for i in range(21)], []), (["../x"], [])]:
            with self.assertRaises(ValueError):
                decision_readiness(self.ws, "p", first, second)
        with self.assertRaisesRegex(ValueError, "Unknown review task"):
            decision_readiness(self.ws, "other", ["schema"], [])

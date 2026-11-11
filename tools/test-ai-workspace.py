"""Exercise context gates with isolated fixtures, without modifying game projects."""

import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("ai_workspace", Path(__file__).with_name("ai-workspace.py"))
workspace = importlib.util.module_from_spec(spec)
spec.loader.exec_module(workspace)


class ContextGateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "project"
        self.home = Path(self.temp.name) / "codex"
        (self.root / "docs").mkdir(parents=True)
        self.home.mkdir()
        (self.root / "AGENTS.md").write_text("Read project context", encoding="utf-8")
        (self.home / "AGENTS.md").write_text("공통 지침", encoding="utf-8")
        (self.root / "rules.md").write_text("실제 원본", encoding="utf-8")
        self.profile = {
            "schema_version": 1, "project": "검증 게임",
            "decisions": [{"id": "audience", "status": "confirmed", "value": "10~20대",
                           "scope": "설계", "date": "2026-11-11",
                           "source": {"kind": "user", "reference": "직접 답변"}}],
            "references": {"rules": "rules.md"},
            "routes": {"general": {"read": ["rules"], "checks": ["원본 확인"]}},
        }

    def run_gate(self, **kwargs):
        (self.root / "docs/project-context.json").write_text(
            json.dumps(self.profile, ensure_ascii=False), encoding="utf-8")
        return workspace.inspect(self.root, codex_home=self.home, **kwargs)

    def test_valid_context_preserves_korean_and_resolves_reference(self):
        report, code = self.run_gate(required=["audience"])
        self.assertEqual(code, 0)
        self.assertEqual(report["decisions"][0]["value"], "10~20대")
        self.assertEqual(report["read"][0]["path"], (self.root / "rules.md").as_posix())

    def test_pending_only_blocks_dependent_work(self):
        self.profile["decisions"].append({"id": "experience", "status": "pending",
                                          "value": None, "question": "우선할 경험은?"})
        report, code = self.run_gate()
        self.assertEqual((code, report["brief"]), (0, "needs_input"))
        report, code = self.run_gate(required=["experience"])
        self.assertEqual(code, 2)
        self.assertEqual(report["required_decisions_unresolved"], ["experience"])

    def test_missing_reference_fails(self):
        self.profile["references"]["rules"] = "missing.md"
        report, code = self.run_gate()
        self.assertEqual(code, 1)
        self.assertTrue(any("Missing reference" in error for error in report["errors"]))

    def test_instruction_limit_fails_and_recovers(self):
        (self.home / "config.toml").write_text("project_doc_max_bytes = 2", encoding="utf-8")
        report, code = self.run_gate()
        self.assertEqual(code, 1)
        self.assertTrue(any("loading limit" in error for error in report["errors"]))
        (self.home / "config.toml").write_text("project_doc_max_bytes = 32768", encoding="utf-8")
        self.assertEqual(self.run_gate()[1], 0)

    def test_duplicate_and_unsourced_decisions_fail(self):
        self.profile["decisions"].append(copy.deepcopy(self.profile["decisions"][0]))
        del self.profile["decisions"][0]["source"]
        report, code = self.run_gate()
        self.assertEqual(code, 1)
        self.assertTrue(any("Duplicate decision" in error for error in report["errors"]))
        self.assertTrue(any("needs value and source" in error for error in report["errors"]))

    def test_unknown_route_fails(self):
        report, code = self.run_gate(task="unknown")
        self.assertEqual(code, 1)
        self.assertTrue(any("requested route" in error for error in report["errors"]))

    def test_override_is_counted(self):
        (self.root / "AGENTS.override.md").write_text("override", encoding="utf-8")
        report, code = self.run_gate()
        self.assertEqual(code, 0)
        self.assertTrue(report["instructions"]["files"][1]["path"].endswith("AGENTS.override.md"))


if __name__ == "__main__":
    unittest.main()

"""Contract tests for the authoring harness, not engine runtime tests."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]
REVISION = "a" * 64


class BoundaryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "meta").mkdir()
        self.context = {
            "status": "ok",
            "model_revision": REVISION,
            "data": {"projects": [{"id": "project-tirzah"}],
                     "model_location": "meta/iomr-model",
                     "metamodel": {"name": "iomr-evolved", "version": "2.0.0"}},
        }
        self.declaration = json.loads((REPO / "meta/iomr-boundary.json").read_text())
        (self.root / "imk.json").write_text((REPO / "imk.json").read_text())
        (self.root / "pyproject.toml").write_text('[project]\nversion = "1.2.3"\n')
        self.request = {"productId": "project-tirzah", "modelId": "tirzah-product-model",
                        "expectedModelRevision": REVISION, "dependencyChanges": []}

    def check(self):
        (self.root / "meta/iomr-boundary.json").write_text(json.dumps(self.declaration))
        for name, payload in [("context", self.context), ("request", self.request)]:
            (self.root / f"{name}.json").write_text(json.dumps(payload))
        run = subprocess.run(
            [sys.executable, str(REPO / "scripts/iomr_boundary.py"), "--root", str(self.root),
             "--context", str(self.root / "context.json"), "--request", str(self.root / "request.json")],
            capture_output=True, text=True, check=False,
        )
        return run.returncode, json.loads(run.stdout)

    def test_release_approval_does_not_imply_runtime_authority(self):
        self.request["dependencyChanges"] = [{
            "phase": "release", "target": "model-approval", "executable": "release review job",
            "reason": "Pin the approved specification for release evidence.",
        }]
        code, result = self.check()
        self.assertEqual(code, 0, result)
        self.assertEqual(result["product"]["release"], "1.2.3")
        self.assertEqual(result["productModel"]["revision"], REVISION)
        self.assertEqual(result["metamodel"]["version"], "2.0.0")
        self.request["dependencyChanges"].append({
            "phase": "runtime", "target": "model-checkpoint", "executable": "Tirzah Engine",
            "reason": "Refuse ordinary memory reads when the release approval checkpoint cannot be verified.",
        })
        code, result = self.check()
        self.assertEqual(code, 1)
        self.assertIn("model is build-time only", result["reason"])

    def test_separate_project_may_explicitly_interpret_model_at_runtime(self):
        self.declaration["product"] = {"projectId": "project-interpreter", "name": "Demo Interpreter",
                                       "releaseVersionSource": "pyproject.toml#project.version"}
        self.declaration["productModel"].update(
            id="demo-spec", name="Demo Interpreter Model", use="runtime-interpreted",
            runtimeConsumers=[{"executable": "demo-worker", "target": "iomr-model",
                               "authority": "ADR-demo-runtime-001"}],
        )
        self.context["data"]["projects"] = [{"id": "project-interpreter"}]
        self.request.update(productId="project-interpreter", modelId="demo-spec")
        change = {"phase": "runtime", "target": "iomr-model", "executable": "demo-worker",
                  "reason": "Interpret workflow steps from the model at runtime.",
                  "authority": "ADR-demo-runtime-001"}
        self.request["dependencyChanges"] = [change]
        code, result = self.check()
        self.assertEqual(code, 0, result)
        change["authority"] = "unrelated-ADR"
        code, result = self.check()
        self.assertEqual(code, 1)
        self.assertIn("not explicitly declared", result["reason"])
        change.update(authority="ADR-demo-runtime-001", target="model-approval")
        self.assertEqual(self.check()[0], 1)

    def test_missing_model_use_is_not_a_runtime_default(self):
        del self.declaration["productModel"]["use"]
        self.assertEqual(self.check()[0], 1)

    def test_stale_model_revision_needs_fresh_review(self):
        self.request["expectedModelRevision"] = "b" * 64
        self.assertEqual(self.check()[0], 1)

    def test_context_must_match_project_and_metamodel(self):
        self.request["productId"] = "project-wrong"
        self.assertEqual(self.check()[0], 1)
        self.request["productId"] = "project-tirzah"
        self.context["data"]["metamodel"]["version"] = "0.0.0"
        self.assertEqual(self.check()[0], 1)

    def test_no_implicit_empty_dependency_list(self):
        del self.request["dependencyChanges"]
        self.assertEqual(self.check()[0], 1)

    def test_mislabelling_runtime_declarations_is_invalid(self):
        self.declaration["productModel"]["runtimeConsumers"] = [
            {"executable": "Tirzah Engine", "target": "model-checkpoint", "authority": "ADR-001"},
        ]
        self.assertEqual(self.check()[0], 1)


if __name__ == "__main__":
    unittest.main()

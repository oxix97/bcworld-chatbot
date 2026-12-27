import hashlib
import json
import unittest
from pathlib import Path
from runpy import run_path

ROOT = Path(__file__).resolve().parents[1]
DATA_FILES = {
    "competencies.json",
    "demo_examples.json",
    "grades.json",
    "user.json",
}


class DemoDataBoundaryTests(unittest.TestCase):
    def test_container_copies_exactly_four_data_files(self):
        dockerignore = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
        self.assertIn("data/**", dockerignore)
        self.assertEqual(
            {line.removeprefix("!data/") for line in dockerignore if line.startswith("!data/") and line != "!data/"},
            DATA_FILES,
        )
        dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8").splitlines()
        copies = [line.split()[1:] for line in dockerfile if line.startswith("COPY data")]
        self.assertEqual(len(copies), 1)
        self.assertEqual(copies[0][-1], "./data/")
        self.assertEqual({Path(name).name for name in copies[0][:-1]}, DATA_FILES)
        # 참고 사례(data/rag/)처럼 다른 모양의 예외로 들어오는 것도 막습니다.
        self.assertEqual(
            {line for line in dockerignore if line.startswith("!")},
            {"!pyproject.toml", "!uv.lock", "!src/", "!data/"} | {f"!data/{name}" for name in DATA_FILES},
        )

    def test_pending_splits_cannot_enter_default_eval_runner(self):
        manifest_file = ROOT / "evals/provenance.json"
        self.assertTrue(manifest_file.is_file(), "require evaluation provenance manifest")
        approved_dataset = run_path(str(ROOT / "evals/provenance.py"))["approved_dataset"]

        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
        self.assertEqual(set(manifest["eval_splits"]), {"development", "validation", "paraphrase"})
        for split in manifest["eval_splits"]:
            with self.subTest(split=split):
                self.assertEqual(manifest["eval_splits"][split]["status"], "pending_provenance")
                with self.assertRaisesRegex(SystemExit, "출처 검증 대기"):
                    approved_dataset(split)
        with self.assertRaisesRegex(SystemExit, "출처 검증 대기"):
            approved_dataset("not-a-split")

    def test_bundled_demo_uses_only_the_explicit_fixture(self):
        preview = json.loads((ROOT / "web/src/preview.json").read_text(encoding="utf-8"))
        self.assertFalse(preview.get("examples"), "do not embed unverified examples in the preview")
        fixture = ROOT / "data/demo_examples.json"
        manifest = json.loads((ROOT / "evals/provenance.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["demo_examples"]["status"], "authored_synthetic")
        self.assertEqual(manifest["demo_examples"]["sha256"], hashlib.sha256(fixture.read_bytes()).hexdigest())
        examples = json.loads(fixture.read_text(encoding="utf-8"))
        self.assertEqual({name:len(turns) for name, turns in examples.items()}, {"성과 1":4, "성과 2":2})
        self.assertTrue(all("가상" in turns[0] for turns in examples.values()))

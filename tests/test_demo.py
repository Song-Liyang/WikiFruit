"""Test the example from a clean, disposable repository layout."""
import hashlib
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


def snapshot(folder):
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in folder.rglob("*") if p.is_file()}


def invoke(cwd, *args):
    proc = subprocess.run(
        [sys.executable, "-E", "-s", "-S", "-B", "-X", "utf8", *args],
        cwd=cwd, capture_output=True, encoding="utf-8", timeout=90,
        stdin=subprocess.DEVNULL,
    )
    if proc.returncode:
        raise AssertionError(proc.stderr or "Example command failed.")
    return proc.stdout


class DemoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name) / "演示 workspace"
        app = cls.root / "app"
        app.mkdir(parents=True)
        script = cls.root / "example" / "demo.py"
        script.parent.mkdir()
        shutil.copyfile(ROOT / "example" / "demo.py", script)
        spec = runpy.run_path(str(script))
        for name in spec["FILES"] + spec["OPTIONAL"]:
            src = ROOT / "app" / name
            if src.is_file():
                shutil.copyfile(src, app / name)
        # Any accidental import from app/ or copy of its settings must fail.
        (app / "settings.json").write_text("not JSON", encoding="utf-8")
        (app / "inbox").mkdir()
        (app / "inbox" / "unrelated.md").write_text("leave alone", encoding="utf-8")
        (app / "WikiFruit.html").write_text("old reader", encoding="utf-8")
        cls.before = snapshot(app)
        cls.report = invoke(cls.root, "example/demo.py")
        cls.demo = cls.root / "demo"

    def command(self, *args):
        return json.loads(invoke(self.demo, "fruit.py", *args))

    def test_demo_is_self_contained(self):
        self.assertIn("demo/WikiFruit.html", self.report)
        self.assertEqual(snapshot(self.root / "app"), self.before)
        self.assertFalse((self.demo / "settings.json").exists())
        self.assertFalse((self.demo / "inbox" / "unrelated.md").exists())
        for name in ("WikiFruit.html", "NOW.md", "TOPICS.md", "wiki/venue.md",
                     "console_app.py", "console.html", "console.js", "console.css"):
            self.assertGreater((self.demo / name).stat().st_size, 0)
        result = self.command("verify")
        self.assertEqual(result["counts"]["asr"], 3)
        self.assertEqual(result["counts"]["notes"], 4)
        self.assertEqual(result["sections"], 6)
        self.assertEqual(result["topics"], 3)
        self.assertEqual(result["terms"], 7)
        self.assertEqual(result["citations"], 14)
        home = json.loads(invoke(self.demo, "-c",
                          "import json, console_app; print(json.dumps(console_app.read('home', {})))"))
        self.assertEqual(home["version"], result["version"])
        self.assertFalse(home["online"])
        self.assertFalse(home["gaps"])

    def test_answer_returns_the_original_speaker_and_line(self):
        answer = self.command("ask", "纸舟夜读定在哪儿？", "--json")
        self.assertEqual(answer["topics"][0]["id"], "venue")
        self.assertIn("灯塔小屋", answer["topics"][0]["summary"])
        pins = [p for section in answer["sections"] for p in section["refs"]]
        ref = next(p["ref"] for p in pins if p["time"] == "00:00:41")
        source = self.command("show", ref, "--around", "1", "--json")
        self.assertEqual(len(source["parts"]), 3)
        self.assertEqual(source["parts"][1]["speaker"], "主持人")
        self.assertIn("定在灯塔小屋", source["parts"][1]["text"])
        chapter = (self.demo / "wiki" / "venue.md").read_text(encoding="utf-8")
        self.assertIn("WikiFruit.html#ref="+ref, chapter)

    def test_alias_and_literal_search(self):
        expanded = self.command("search", "漂流篮", "--json")
        literal = self.command("search", "漂流篮", "--literal", "--json")
        self.assertGreater(expanded["matched"], 0)
        self.assertEqual(literal["matched"], 0)
        self.assertEqual(self.command("ask", "席位还有吗？", "--json")["topics"][0]["id"], "places")
        self.assertEqual(self.command("ask", "漂流篮的书什么时候还？", "--json")["topics"][0]["id"], "loans")

    def test_decisions_are_read_only_and_cite_the_original_evidence(self):
        before = snapshot(self.demo)
        args = ("decisions", "纸舟读书会", "场地", "晚场", "--json")
        answer = self.command(*args)
        self.assertEqual(answer["current"], "灯塔小屋")
        idea, choice, receipt = answer["history"]
        self.assertEqual(receipt["status"], "confirmed")
        first = self.command(*args, "--as-of", idea["recorded"])
        self.assertIsNone(first["current"])
        self.assertEqual([r["state"] for r in first["history"]], ["proposed"])
        second = self.command(*args, "--as-of", choice["recorded"])
        self.assertEqual(second["current"], "灯塔小屋")
        self.assertEqual(second["history"][-1]["status"], "decided")
        evidence = self.command("show", choice["refs"][0], "--around", "0", "--json")
        self.assertEqual(evidence["parts"][0]["time"], "00:00:41")
        self.assertEqual(before, snapshot(self.demo))

    def test_decisions_reject_missing_or_later_evidence(self):
        copy = self.root / "invalid-evidence"
        shutil.copytree(self.demo, copy)
        path = copy / "memory" / "decisions" / "history.json"
        idea, choice, _ = json.loads(path.read_text(encoding="utf-8"))
        for refs, error in [(["missing.ref"], "没有这条来源"), (choice["refs"], "晚于记录日")]:
            with self.subTest(refs=refs):
                path.write_text(json.dumps([dict(idea, refs=refs)]), encoding="utf-8")
                with self.assertRaisesRegex(AssertionError, error):
                    invoke(copy, "fruit.py", "decisions", "纸舟读书会", "场地", "晚场")

    def test_review_has_no_deadlines(self):
        agenda = self.command("agenda")
        self.assertEqual({t["id"] for t in agenda["review"]}, {"entry", "cutoff"})
        self.assertFalse(agenda["due"] or agenda["active"])
        for t in agenda["review"]:
            self.assertEqual(t["state"], "review")
            self.assertFalse(t["due"])
            self.assertEqual(len(t["refs"]), 1)

    def test_repeat_run_preserves_existing_files(self):
        marker = self.demo / "my-edits.md"
        marker.write_text("Keep this file.", encoding="utf-8")
        before = snapshot(self.demo)
        output = invoke(self.root, "example/demo.py")
        self.assertIn("demo-2/WikiFruit.html", output)
        self.assertEqual(before, snapshot(self.demo))
        self.assertFalse((self.root / "demo-2" / marker.name).exists())
        self.assertEqual(snapshot(self.root / "app"), self.before)


if __name__ == "__main__":
    unittest.main()

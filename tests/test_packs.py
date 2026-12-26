"""Synthetic archive snapshots. No downloaded meeting data or network required."""

from hashlib import sha256
import json
from pathlib import Path
import unittest
import warnings
from zipfile import ZipFile

if __package__:
    from .test_support import Scratch
else:
    from test_support import Scratch
from packs import PackError, discover_packs


def encode(obj):
    return json.dumps(obj, ensure_ascii=False).encode()


INFO = "minutes_get_info.json"
SUMMARY = "minutes_get_summary.json"
PAGE = "minutes_get_transcription_page_001.json"
FOLDER = "data/例会/"


def sample():
    info = dict(taskUuid="abc", title="测试例会", startTime=1704124800000)
    summary = dict(fullSummary="## 确认\n\n- 本周完成 {origin:1.56}\n![图](https://example.invalid/p)")
    row = dict(paragraphId=9007199254740993, startTime=1560, nickName="乙", paragraph="原文")
    return {
        FOLDER+INFO: encode({"result": info}),
        FOLDER+SUMMARY: encode({"result": summary}),
        FOLDER+PAGE: encode({"result": {"paragraphList": [row]}}),
        "raw_index.json": encode({"records": {"abc": {"folder": "例会",
                            "transcriptionComplete": True, "transcriptionPages": 1,
                            "transcriptionParagraphs": 1}, "unrelated": {}}}),
        "unused.py": b"raise RuntimeError()",
        "unused.json": b"not JSON",
    }


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        tmp = Scratch()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def pack(self, files, date="20240124"):
        path = self.folder / f"dingtalk-sync-{date}-sanitized.zip"
        with ZipFile(path, "w") as z:
            for name, data in files.items():
                z.writestr(name, data)
        return path

    def records(self):
        return list(discover_packs(self.folder))

    def test_read_only_and_order(self):
        new = self.pack(sample(), "20240125-073000")
        old = self.pack(sample(), "20240124-180000")
        (self.folder / "dingtalk-sync-20240120.zip").write_bytes(b"ignored")
        before = set(self.folder.iterdir())
        a, b = self.records()
        self.assertEqual(before, set(self.folder.iterdir()))
        self.assertEqual(a["issues"], [])
        self.assertEqual(a["day"], "2024-01-02")
        self.assertEqual(a["uid"], "abc")
        self.assertEqual(a["parts"][1]["pid"], "3")
        self.assertEqual(a["parts"][1]["text"], "本周完成")
        self.assertEqual(a["parts"][1]["loc"],
                         f"{old.name}!/{FOLDER}{SUMMARY}#/result/fullSummary:L3")
        self.assertEqual(b["parts"][-1]["loc"],
                         f"{new.name}!/{FOLDER}{PAGE}#/result/paragraphList/0")
        self.assertEqual(a["parts"][-1]["pid"], "9007199254740993")
        self.assertEqual(a["parts"][-1]["ms"], 1560)
        self.assertNotIn("https://", str(a))

    def test_gaps_and_partial_end(self):
        files = sample()
        row = json.loads(files.pop(FOLDER+PAGE))
        row["result"]["hasNext"] = True
        files[FOLDER+PAGE.replace("001", "002")] = encode(row)
        files["raw_index.json"] = encode({"records": {"abc": {
            "transcriptionParagraphs": 5, "transcriptionPages": 2, "transcriptionComplete": False}}})
        self.pack(files)
        a = self.records()[0]
        self.assertIn("转写缺第 1 页", a["issues"])
        self.assertIn("转写缺第 3 页及可能的后续页", a["issues"])
        self.assertIn("原始段落数与采集清单不一致", a["issues"])
        self.assertIn("清单标记转写未完成", a["issues"])
        self.assertEqual(a["parts"][-1]["text"], "原文")

    def test_empty_and_overlapping_pages(self):
        files = sample()
        files[FOLDER+PAGE.replace("001", "002")] = files[FOLDER+PAGE]
        files.pop("raw_index.json")
        self.pack(files)
        a = self.records()[0]
        self.assertEqual(sum(p["kind"] == "asr" for p in a["parts"]), 1)
        self.pack({FOLDER+INFO: files[FOLDER+INFO]})
        a = self.records()[0]
        self.assertEqual(a["parts"], [])
        self.assertIn("无正文", a["issues"])

    def test_source_and_transport_checks_for_both_manifest_formats(self):
        files = sample()
        source = "a"*64
        received = sha256(files[FOLDER+PAGE]).hexdigest()
        files["raw_index.json"] = encode({"records": {"abc": {
            "endpoints": {PAGE: {"sha256": source}}}}})
        for manifest in (
            [{"file": FOLDER+PAGE, "source_sha256": source, "transport_sha256": received}],
            {"members": [{"member": FOLDER+PAGE, "sourceSha256": source, "transportSha256": received}]},
        ):
            files["transport_manifest.json"] = encode(manifest)
            self.pack(files)
            self.assertEqual(self.records()[0]["issues"], [])
            self.pack({**files, FOLDER+PAGE: b"{}"})
            with self.assertRaisesRegex(PackError, "传输校验"):
                self.records()
        files.pop("transport_manifest.json")
        self.pack(files)
        with self.assertRaisesRegex(PackError, "采集清单"):
            self.records()

    def test_broken_archives_fail_explicitly(self):
        path = self.pack(sample())
        path.write_bytes(b"invalid archive")
        with self.assertRaises(PackError):
            self.records()
        for bad in ({"../"+INFO: b"{}"}, {FOLDER+PAGE: b"{}"},
                    {**sample(), FOLDER+INFO: b"invalid JSON"},
                    {**sample(), FOLDER+PAGE: encode({"result": {"taskUuid": "other"}})}):
            self.pack(bad)
            with self.assertRaises(PackError):
                self.records()
        self.pack(sample())
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            with ZipFile(path, "a") as z:
                z.writestr(FOLDER+INFO, b"{}")
        with self.assertRaisesRegex(PackError, "重复文件"):
            self.records()


if __name__ == "__main__":
    unittest.main()

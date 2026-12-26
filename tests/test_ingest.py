"""Small, offline fixtures. Nothing here reads the real meeting directory."""

import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch

if __package__:
    from .test_support import Scratch
else:
    from test_support import Scratch
import ingest


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def paragraph(pid, text="讨论", ms=0):
    return dict(paragraphId=pid, paragraph=text, startTime=ms, nickName="发言人 1",
                speakerDisplay={"nickName": "甲"})


def summary(uid, body):
    return {"taskUuid": uid, "summary": {"result": {"fullSummary": body}}}


class ImportTests(unittest.TestCase):
    def setUp(self):
        tmp = Scratch()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name) / "exports"
        self.old = self.base / "dingtalk_minutes_downloads"
        self.folder = self.old / "06-25_sample"
        self.new = self.base / "sync_20261112"
        self.cache = self.base.parent / "cache"
        self.row = dict(taskUuid="a", title="同名例会", startTime=1704124800000)

    def add_old(self, expected=(1,)):
        files = {self.page(i).name: "ok" for i in expected}
        write(self.old / "index.json", {
            "records": {"a": {"folder": self.folder.name, "endpoints": files}}})

    def page(self, n):
        return self.folder / f"minutes_get_transcription_page_{n:03d}.json"

    def records(self, cache=None):
        return {m["uid"]: m for m in ingest.discover_local(self.base, cache)}

    def test_id_join_across_exports_and_same_title(self):
        self.add_old()
        write(self.page(1), {"result": {"paragraphList": [paragraph(123, ms=0)]}})
        write(self.new / "accessible_list.json", [self.row, dict(self.row, taskUuid="b")])
        write(self.new / "summary_batch_00.json", {"results": [
            summary("a", "\n## 主题\n\n - **已确认**\n---"), summary("b", "")]})
        records = self.records()
        self.assertEqual(set(records), {"a", "b"})
        self.assertIn("无正文", records["b"]["issues"])
        a = records["a"]
        self.assertEqual(a["day"], "2024-01-02")  # midnight in Shanghai
        self.assertEqual(a["title"], "同名例会")
        self.assertEqual([p["pid"] for p in a["parts"]], ["2", "4", "123"])
        self.assertEqual(a["parts"][1]["loc"],
                         "sync_20261112/summary_batch_00.json#/results/0/summary/result/fullSummary:L4")
        self.assertEqual(a["parts"][1]["text"], "已确认")
        self.assertTrue(a["parts"][-1]["loc"].endswith("001.json#/result/paragraphList/0"))
        self.assertEqual(a["parts"][-1]["ms"], 0)
        self.assertEqual(a["parts"][-1]["speaker"], "甲")

    def test_gaps_corrupt_page_and_overlapping_records(self):
        self.add_old(expected=(1, 2, 3, 4))
        write(self.page(1), {"result": {"hasNext": True, "paragraphList": [paragraph(7)]}})
        write(self.page(2), {"returncode": 1, "stderr": "ignore-me"})
        write(self.page(3).with_suffix(".json.error.json"), {"error": "ignore-me"})
        write(self.page(4), {"result": {"hasNext": True,
                                       "paragraphList": [paragraph(7), paragraph(8)]}})
        a = self.records()["a"]
        self.assertEqual([p["pid"] for p in a["parts"]], ["7", "8"])
        self.assertIn("转写第 2 页读取失败", a["issues"])
        self.assertIn("转写缺第 3 页", a["issues"])
        self.assertIn("转写缺第 5 页及可能的后续页", a["issues"])
        self.assertNotIn("ignore-me", str(a))

    def test_fallback_and_snapshot_priority(self):
        self.add_old()
        write(self.page(1), {"result": {"paragraphList": [paragraph(2, "旧版本")]}})
        write(self.new / "accessible_list.json", [self.row])
        write(self.new / "summary_batch_01.json", {"results": [summary("a", "旧摘要")]})
        write(self.new / "transcript_fallback.json", {"results": [{
            "taskUuid": "a", "transcript": {"taskUuid": "a", "path": "../../unused.json"}}]})
        write(self.new / "transcripts/a.json", {
            "taskUuid": "a", "paragraphList": [paragraph(2, "新版本")], "complete": True})
        newer = self.base / "sync_20261201"
        write(newer / "accessible_list.json", [dict(self.row, title="修订后的会议名")])
        write(newer / "summary_batch_00.json", {"results": [summary("a", "")]})
        a = self.records()["a"]
        self.assertEqual(a["title"], "修订后的会议名")
        self.assertEqual([p["text"] for p in a["parts"]], ["旧摘要", "新版本"])
        self.assertTrue(a["parts"][-1]["loc"].endswith("a.json#/paragraphList/0"))
        write(newer / "summary_batch_00.json", {"results": [summary("a", "更新版本")]})
        self.assertEqual(self.records()["a"]["parts"][0]["text"], "更新版本")

    def test_mismatched_uuid_and_incomplete_transcript(self):
        write(self.new / "accessible_list.json", [self.row])
        path = self.new / "transcripts/a.json"
        write(path, {"taskUuid": "b", "paragraphList": [paragraph(9)]})
        a = self.records()["a"]
        self.assertEqual(a["parts"], [])
        self.assertIn("转写文件 UUID 不一致", a["issues"])
        write(path, {"taskUuid": "a", "paragraphCount": 2, "paragraphList": [paragraph(9)]})
        a = self.records()["a"]
        self.assertEqual(len(a["parts"]), 1)
        self.assertIn("回退转写不完整", a["issues"])

    def test_masking_and_cache_invalidation(self):
        self.add_old()
        write(self.folder / "list_item.json", {
            "title": "旧标题", "startTimeISO": "2025-01-02T17:01:13Z", "uuid": "a"})
        write(self.folder / "minutes_get_summary.json", {"result": {
            "fullSummary": "![图](https://example.invalid/image?auth=private)\n"
                           "记录 <time data-ts='2025'>周二</time>\n"
                           "网址 https://example.invalid/private\n数值 <5，保留"}})
        page = self.page(1)
        write(page, {"result": {"paragraphList": [paragraph(1, "token=private")],
                                "nextToken": "private"}})
        a = self.records(self.cache)["a"]
        self.assertEqual(a["day"], "2025-01-03")
        self.assertIn("数值 <5，保留", str(a))
        self.assertNotIn("private", str(a))
        self.assertFalse(any(b"private" in p.read_bytes() for p in self.cache.iterdir()))
        with patch.object(ingest, "_transcription", side_effect=AssertionError("cache miss")):
            self.assertEqual(a, self.records(self.cache)["a"])
        write(page, {"result": {"paragraphList": [paragraph(2, "改正文稿")]}})
        b = self.records(self.cache)["a"]
        self.assertEqual(b["parts"][-1]["text"], "改正文稿")
        stamp = page.stat().st_mtime_ns
        size = page.stat().st_size
        write(page, {"result": {"paragraphList": [paragraph(3, "再次更正")]}})
        self.assertEqual(page.stat().st_size, size)
        os.utime(page, ns=(stamp, stamp+2_000_000_000))
        self.assertEqual(self.records(self.cache)["a"]["parts"][-1]["text"], "再次更正")

    def test_embedded_legacy_summary_and_inline_transcript(self):
        write(self.new / "accessible_list.json", [self.row])
        body = json.dumps({"overview": "概述", "theme": {"icon": "not-indexed"},
                           "details": [{"detail_json": {"blocks": [{"content": ["结论"]}]}}]})
        write(self.new / "summary_batch_00.json", {"results": [summary("a", body)]})
        write(self.new / "transcript_fallback.json", {"results": [{
            "taskUuid": "a", "transcript": {"paragraphList": [paragraph(8)]}}]})
        parts = self.records()["a"]["parts"]
        self.assertEqual([p["text"] for p in parts], ["概述", "结论", "讨论"])
        self.assertTrue(parts[-1]["loc"].endswith("#/results/0/transcript/paragraphList/0"))

    def test_bad_manifests_do_not_look_like_empty_exports(self):
        with self.assertRaises(FileNotFoundError):
            self.records()
        write(self.old / "index.json", {"records": {"a": {"folder": "../other"}}})
        with self.assertRaises(ValueError):
            self.records()


if __name__ == "__main__":
    unittest.main()

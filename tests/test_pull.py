"""Offline contract checks for dws +list-all and +detail. Never runs dws."""

from datetime import date
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

if __package__:
    from .test_support import Scratch
else:
    from test_support import Scratch
import pull as reader
import sources


def response(data, code=0, **extra):
    return subprocess.CompletedProcess([], code, json.dumps(
        dict(ok=not code, data=data, **extra), ensure_ascii=False).encode(), b"")


def listing(*uids, complete=True):
    rows = [dict(taskUuid=uid, startTime=1704124800000+i, title="同名例会",
                 url="https://example.invalid/private") for i, uid in enumerate(uids)]
    return response(dict(minutes=rows, complete=complete, count=len(rows), scope="all"),
                    meta={"pagination": {"endpoint_exhausted": complete}})


def details(*uids, partial=False, summary=True):
    rows = []
    for uid in uids:
        row = {"taskUuid": uid, "complete": not partial,
               "transcript": {"complete": not partial, "taskUuid": uid, "paragraphCount": 1,
                              "paragraphList": [dict(paragraphId=10**18, startTime=1270,
                                                     paragraph="原句 密码：private", unionId="private",
                                                     speakerDisplay={"nickName": "乙", "avatarUrl": "private"})]}}
        if summary:
            row["summary"] = {"success": True, "result": {
                "fullSummary": "## 项目\n\n- 今日会议 {origin:1.27}\n![图](https://x.invalid/private)"}}
        rows.append(row)
    return response(dict(results=rows, complete=not partial), code=int(partial))


class PullTests(unittest.TestCase):
    def setUp(self):
        tmp = Scratch()
        self.addCleanup(tmp.cleanup)
        self.live = Path(tmp.name) / "private" / "live"
        process = patch.object(reader.subprocess, "run")
        self.run = process.start()
        self.addCleanup(process.stop)
        binary = patch.object(reader, "dws_exe", return_value="dws")
        binary.start()
        self.addCleanup(binary.stop)
        opt_in = patch.object(sources, 'settings', return_value={'minutes_online': True})
        opt_in.start()
        self.addCleanup(opt_in.stop)
        today = patch.object(reader, "_today", return_value=date(2024, 1, 2))
        today.start()
        self.addCleanup(today.stop)

    def test_readonly_commands_masked_and_resolvable(self):
        self.run.side_effect = [listing("A", "B"), details("A")]
        result = reader.pull(self.live, {"B"})
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["saved"], 1)
        args = [call.args[0] for call in self.run.call_args_list]
        self.assertEqual(args[0][:4], ["dws", "minutes", "+list-all", "--page-all"])
        self.assertEqual(args[1][:5], ["dws", "minutes", "+detail", "--ids", "A"])
        self.assertIn("summary,transcript", args[1])
        self.assertIn("inline", args[1])
        self.assertEqual(self.run.call_count, 2)
        doc, = reader.discover_live(self.live)
        self.assertEqual(doc["uid"], "A")
        self.assertEqual(doc["parts"][-1]["pid"], str(10**18))
        self.assertEqual(doc["parts"][-1]["ms"], 1270)
        self.assertEqual(doc["parts"][-1]["speaker"], "乙")
        self.assertEqual(doc["parts"][1]["pid"], "3")
        for part in doc["parts"]:
            file, index = part["loc"].split("#/parts/")
            raw = (self.live.parent.parent / file).read_bytes()
            self.assertEqual(json.loads(raw)["parts"][int(index)], part)
            self.assertNotIn(b"private\"", raw)
            self.assertNotIn(b"https://", raw)
            self.assertNotIn(b"unionId", raw)

    def test_window_priority_bound_and_resume(self):
        ids = [f"A{i}" for i in range(13)]
        self.run.side_effect = [listing(*ids, "old"), details(*ids[1:]),
                                listing(*ids, "old"), details(ids[0]), listing(*ids, "old"),
                                details("old"), listing(*ids, "old")]
        def step(limit):
            return reader.pull(self.live, {"old"}, limit=limit, summary_only={"old"})
        self.assertEqual(step(40)["saved"], 12)
        self.assertEqual(step(1)["remaining"], 1)
        self.assertEqual(step(12)["saved"], 1)
        self.assertEqual(step(12)["status"], "idle")
        self.assertEqual(len(list(reader.discover_live(self.live))), 14)
        self.assertEqual(self.run.call_count, 7)

    def test_shanghai_date_filter(self):
        rows = [dict(taskUuid="before", startTime="2024-01-01T15:59:59Z"),
                dict(taskUuid="today", startTime="2024-01-01T16:00:00Z"),
                dict(taskUuid="future", startTime="2024-01-02T16:00:00Z")]
        self.run.side_effect = [response(dict(minutes=rows, complete=True)), details("today")]
        report = reader.pull(self.live, set(), days=1)
        self.assertEqual(report["eligible"], 1)
        self.assertEqual(next(reader.discover_live(self.live))["day"], "2024-01-02")

    def test_partial_bundle_is_not_complete_then_filled(self):
        self.run.side_effect = [listing("A"), details("A", partial=True),
                                listing("A"), details("A", summary=False)]
        report = reader.pull(self.live, set())
        self.assertEqual((report["status"], report["partial"], report["remaining"]), ("partial", 1, 1))
        doc = next(reader.discover_live(self.live))
        self.assertTrue(all(p["kind"] == "summary" for p in doc["parts"]))
        self.assertIn("分页不完整", str(doc["issues"]))
        report = reader.pull(self.live, {"A"})
        self.assertEqual(report["saved"], 1)
        doc = next(reader.discover_live(self.live))
        self.assertEqual({p["kind"] for p in doc["parts"]}, {"summary", "asr"})

    def test_missing_detail_never_advances_checkpoint_or_blocks_queue(self):
        self.run.side_effect = [listing("older", "later"), response(dict(complete=False, results=[])),
                                listing("older", "later"), details("older"),
                                listing("older", "later"), details("later")]
        result = reader.pull(self.live, set(), limit=1)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["saved"], 0)
        self.assertEqual(list(reader.discover_live(self.live)), [])
        self.assertEqual(reader.pull(self.live, set(), limit=1)["saved"], 1)
        self.assertEqual(next(reader.discover_live(self.live))["uid"], "older")
        self.assertEqual(reader.pull(self.live, set(), limit=1)["remaining"], 0)

    def test_auth_lock_and_cli_failures_never_leak_or_write(self):
        cases = [
            (subprocess.CompletedProcess([], 1, b"", b"private/.data.lock access is denied"), "锁"),
            (subprocess.CompletedProcess([], 1, b"", b"OAuth token private"), "授权"),
            (subprocess.CompletedProcess([], 0, b"private", b""), "JSON"),
            (FileNotFoundError("private"), "找不到 dws"),
            (subprocess.TimeoutExpired("private", 1), "超时"),
        ]
        for fake, hint in cases:
            self.run.side_effect = [fake]
            with self.assertRaisesRegex(reader.PullError, hint) as error:
                reader.pull(self.live, set())
            self.assertNotIn("private", str(error.exception))
            self.assertFalse(self.live.exists())

    def test_unfinished_list_wrong_id_or_partial_scope(self):
        for calls in ([listing("A", complete=False)], [listing("A"), details("B")],
                      [response(dict(minutes=[], scope="mine", complete=True))],
                      [response(dict(minutes=[], complete=True, count=5))],
                      [response(dict(minutes=[], complete=True), meta={"pagination": {"next_token": "private"}})]):
            self.run.side_effect = calls
            with self.assertRaises(reader.PullError):
                reader.pull(self.live, set())
            self.assertFalse(self.live.exists())

    def test_bad_detail_or_auth_preserves_prior(self):
        self.run.side_effect = [listing("A"), details("A", partial=True), listing("A"),
                                subprocess.CompletedProcess([], 1, b"", b"OAuth private")]
        reader.pull(self.live, set())
        before = {p.name: p.read_bytes() for p in self.live.iterdir()}
        with self.assertRaisesRegex(reader.PullError, "授权"):
            reader.pull(self.live, set())
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.live.iterdir()})

    def test_legal_empty_and_illegal_response(self):
        self.run.side_effect = [listing(), response(dict(complete=True, items=[]))]
        self.assertEqual(reader.pull(self.live, set())["status"], "idle")
        with self.assertRaises(reader.PullError):
            reader.pull(self.live, set())
        self.assertFalse(self.live.exists())


if __name__ == "__main__":
    unittest.main()

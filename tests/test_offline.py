"""Offline first run and optional minutes gate. No external client is launched."""
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest


ROOT = Path(__file__).resolve().parents[1]


class OfflineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        spec = runpy.run_path(str(ROOT / "example" / "demo.py"))
        for name in spec["FILES"] + spec["OPTIONAL"]:
            if (ROOT / "app" / name).is_file():
                shutil.copyfile(ROOT / "app" / name, self.folder / name)

    def check_script(self, code):
        prelude = """
        import json, sys, shutil, subprocess
        from pathlib import Path
        from unittest.mock import patch
        def blocked(*args, **kwargs):
            raise AssertionError("Unexpected external process")
        subprocess.run = blocked
        subprocess.Popen = blocked
        shutil.which = blocked
        import sources, engine, fruit, pull, refresh, console_app
        """
        result = subprocess.run(
            [sys.executable, "-E", "-s", "-S", "-B", "-X", "utf8", "-c",
             textwrap.dedent(prelude) + textwrap.dedent(code)],
            cwd=self.folder, capture_output=True, encoding="utf-8", timeout=30,
            stdin=subprocess.DEVNULL,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_no_setting_and_false_like_settings_fail_closed(self):
        self.check_script("""
        assert sources.settings() == {}
        for flag in (None, False, 0, 1, '1', 'true', 'false', [], {}):
            if flag is not None:
                Path('settings.json').write_text(json.dumps({'minutes_online': flag}))
            assert not sources.minutes_enabled()
            for method in (
                fruit.pull, refresh.run, pull._call,
                lambda: pull.pull(Path('test-live'), set()),
                lambda: console_app.mutate('refresh', {}),
                lambda: fruit.run(fruit.parser().parse_args(['refresh'])),
            ):
                try:
                    method()
                except ValueError as exc:
                    assert 'minutes_online' in str(exc), exc
                else:
                    raise AssertionError("Operation should require explicit opt-in")
        assert not Path('private').exists()
        """)

    def test_notes_only_setup_and_local_rebuild(self):
        self.check_script("""
        def cli(*args):
            return fruit.run(fruit.parser().parse_args(args))
        result = cli('note', '阅读摘记', '本周准备重读河流题材的短篇。')
        assert result['counts']['notes'] == 1
        assert cli('search', '短篇', '--json')['matched'] == 1
        assert cli('verify')['verified'] == 1
        assert not console_app.read('home', {})['online']
        Path('settings.json').write_text(json.dumps({'minutes_online': True}))
        assert console_app.read('home', {})['online']
        assert cli('sync')['new'] == 0
        assert cli('sources')['supplementary_notes'] == 1
        assert cli('ask', '短篇', '--json')['sources']
        assert not Path('private/live').exists()
        """)

    def test_explicit_read_populates_empty_workspace_and_can_be_disabled(self):
        self.check_script("""
        Path('settings.json').write_text(json.dumps({'minutes_online': True}))
        uid = 'paper-boat'
        day = engine.now()[:10]
        listing = {'minutes': [{'taskUuid': uid, 'title': '读书会', 'startTimeISO': day}]}
        details = {'complete': True, 'results': [{
            'taskUuid': uid, 'complete': True,
            'summary': {'success': True, 'result': {'fullSummary': '座位已定'}},
            'transcript': {'complete': True, 'taskUuid': uid, 'paragraphCount': 1,
                           'paragraphList': [{'paragraphId': 1, 'paragraph': '留两把椅子',
                                              'startTime': 18000, 'nickName': '主持人'}]},
        }]}
        with patch.object(pull, '_call', side_effect=[(listing, False), (details, False)]) as client:
            result = refresh.run()
            assert result['online'] == 'ok', result
            assert result['local']['counts']['asr'] == 1
            assert client.call_count == 2
        Path('settings.json').unlink()
        assert not console_app.read('home', {})['online']
        assert engine.sync()['new'] == 0
        assert console_app.read('lookup', {'q': '椅子'})['matched'] == 1
        assert fruit.verification()['verified'] == 2
        """)


if __name__ == "__main__":
    unittest.main()

"""Isolated publication and cleanup checks. No application state is opened."""
import errno
import os
from pathlib import Path
import threading
import unittest
from unittest.mock import patch

if __package__:
    from .test_support import Scratch
else:
    from test_support import Scratch
import engine as E


def denied(code):
    exc=PermissionError(errno.EACCES,'synthetic denial')
    exc.winerror=code
    return exc


class AtomicWrites(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(Scratch()))
        self.target=self.root/'snapshot.json'
        self.target.write_bytes(b'old')

    def assert_only(self,expected=b'old'):
        self.assertEqual(list(self.root.iterdir()),[self.target])
        self.assertEqual(self.target.read_bytes(),expected)

    def test_retries_use_one_synced_file_and_keep_previous_visible(self):
        original=os.replace
        attempts=[]
        def replace(src,dst):
            self.assertEqual(dst,self.target)
            self.assertEqual(dst.read_bytes(),b'old')
            self.assertEqual(src.read_bytes(),'新记录'.encode())
            attempts.append(src)
            if len(attempts)==1:raise denied(32)
            if len(attempts)==2:raise denied(33)
            return original(src,dst)
        with patch.object(E.os,'replace',side_effect=replace),\
             patch.object(E.os,'fsync',wraps=os.fsync) as sync,\
             patch.object(E.time,'sleep') as sleep:
            E.atomic(self.target,'新记录')
        self.assertEqual(len(set(attempts)),1)
        self.assertEqual(sleep.call_count,2)
        sync.assert_called_once()
        self.assert_only('新记录'.encode())

    def test_permanent_permission_denial_and_other_errors_fail_immediately(self):
        for failure in (PermissionError(errno.EACCES,'denied'),denied(5),denied(1314),
                        OSError(errno.ENOSPC,'disk full'),FileNotFoundError('absent')):
            with self.subTest(failure=failure),patch.object(E.os,'access',return_value=False),\
                 patch.object(E.os,'replace',side_effect=failure) as replace,\
                 patch.object(E.time,'sleep') as sleep:
                with self.assertRaises(OSError) as raised:E.atomic(self.target,b'new')
                self.assertIs(raised.exception,failure)
                replace.assert_called_once()
                sleep.assert_not_called()
                self.assert_only()

    def test_access_denied_directory_is_not_retried_or_modified(self):
        with patch.object(E.os,'replace',side_effect=denied(5)) as replace,\
             patch.object(E.time,'sleep') as sleep:
            folder=self.root/'folder'
            folder.mkdir()
            with self.assertRaises(PermissionError):E.atomic(folder,b'new')
            replace.assert_called_once()
            sleep.assert_not_called()
            folder.rmdir()
        self.assert_only()

    def test_persistent_conflict_has_bounded_delay_and_preserves_destination(self):
        for code in (5,32,33):
            with self.subTest(code=code),patch.object(E.os,'replace',side_effect=denied(code)) as replace,\
                 patch.object(E.time,'sleep') as sleep:
                with self.assertRaises(PermissionError) as raised:E.atomic(self.target,b'new')
                self.assertEqual(raised.exception.winerror,code)
                self.assertGreater(sleep.call_count,1)
                self.assertLessEqual(sum(c.args[0] for c in sleep.call_args_list),1.1)
                self.assertEqual(replace.call_count,sleep.call_count+1)
                self.assert_only()

    def test_partial_write_or_sync_failure_leaves_no_temporary(self):
        with patch.object(E.os,'replace') as replace:
            with self.assertRaises(TypeError):E.atomic(self.target,object())
            self.assert_only()
            with patch.object(E.os,'fsync',side_effect=OSError(errno.ENOSPC,'disk full')):
                with self.assertRaises(OSError) as raised:E.atomic(self.target,b'new')
                self.assertEqual(raised.exception.errno,errno.ENOSPC)
            replace.assert_not_called()
            self.assert_only()

    def test_cleanup_retries_a_busy_temporary_and_preserves_primary_error(self):
        original=Path.unlink
        blocked=[]
        def unlink(path,**kw):
            self.assertNotEqual(path,self.target)
            if not blocked:
                blocked.append(path)
                raise denied(32)
            return original(path,**kw)
        failure=OSError(errno.ENOSPC,'disk full')
        with patch.object(E.os,'fsync',side_effect=failure),patch.object(Path,'unlink',unlink),\
             patch.object(E.time,'sleep') as sleep:
            with self.assertRaises(OSError) as raised:E.atomic(self.target,b'new')
            self.assertIs(raised.exception,failure)
            sleep.assert_called_once()
        self.assert_only()

    def test_cleanup_permanently_denied_keeps_primary_error_and_reports_residue(self):
        failure=OSError(errno.ENOSPC,'disk full')
        with patch.object(E.os,'replace',side_effect=failure),\
             patch.object(Path,'unlink',side_effect=PermissionError('cleanup denied')):
            with self.assertRaises(OSError) as raised:E.atomic(self.target,b'new')
            self.assertIs(raised.exception,failure)
            self.assertIn('未能清理',str(raised.exception.__notes__))
        self.assertEqual(self.target.read_bytes(),b'old')
        self.assertEqual(len(list(self.root.iterdir())),2)

    @unittest.skipUnless(os.name=='nt','Windows file sharing semantics')
    def test_windows_reader_releases_after_actual_replace_conflict(self):
        opened=threading.Event()
        release=threading.Event()
        closed=threading.Event()
        observed=[]
        def reader():
            with self.target.open('rb') as f:
                opened.set()
                release.wait(5)
                observed.append(f.read())
            closed.set()
        worker=threading.Thread(target=reader)
        worker.start()
        pauses=[]
        def pause(delay):
            pauses.append(delay)
            if len(pauses)==2:
                release.set()
                self.assertTrue(closed.wait(3))
        try:
            self.assertTrue(opened.wait(3))
            with patch.object(E.time,'sleep',side_effect=pause):
                E.atomic(self.target,b'new')
        finally:
            release.set()
            worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertGreaterEqual(len(pauses),2)
        self.assertEqual(observed,[b'old'])
        self.assert_only(b'new')


if __name__=='__main__':
    unittest.main()

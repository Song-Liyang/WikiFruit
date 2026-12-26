"""Disposable workspaces for synthetic fixtures."""
from pathlib import Path
import sys
import time
from tempfile import TemporaryDirectory

APP = Path(__file__).resolve().parents[1] / 'app'
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))


class Scratch(TemporaryDirectory):
    def cleanup(self):
        # Windows may release SQLite or indexed file handles after close returns.
        for n in range(7):
            try:
                return super().cleanup()
            except OSError as e:
                if getattr(e, 'winerror',None) not in (32,145) or n==6: raise
                time.sleep(.04 * (n+1))

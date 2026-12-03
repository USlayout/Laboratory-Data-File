"""Regression checks for short-lived GUI sessions and diagnostics."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.diagnostics import session_diagnostics


class StartupTests(unittest.TestCase):
    def test_diagnostics_records_python_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            with session_diagnostics(directory) as logger:
                try:
                    raise ValueError("diagnostic test")
                except ValueError:
                    logger.exception("callback failed")
            contents = (Path(directory) / "runtime.log").read_text(encoding="utf-8")
            self.assertIn("Session started", contents)
            self.assertIn("ValueError: diagnostic test", contents)

    def test_repeated_startup_and_close_with_pending_history(self):
        code = '''
import tempfile
import time
import tkinter as tk
from pathlib import Path
from unittest.mock import patch
from tools.benchmark_gui import main
from tools.diagnostics import session_diagnostics
from tools.history import History

original_mainloop = tk.Tk.mainloop
def short_mainloop(root, *args):
    root.after(50, root.quit)
    return original_mainloop(root, *args)
def slow_history(history):
    time.sleep(.2)
    return []
with tempfile.TemporaryDirectory() as folder:
    with patch.object(tk.Tk, "mainloop", short_mainloop), patch.object(History, "entries", slow_history), patch("tools.diagnostics.session_diagnostics", lambda: session_diagnostics(Path(folder))):
        main()
'''
        for index in range(20):
            with self.subTest(launch=index + 1):
                child = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=15)
                self.assertEqual(child.returncode, 0, child.stdout + child.stderr)
                self.assertNotIn("Tcl_AsyncDelete", child.stderr)


if __name__ == "__main__":
    unittest.main()
